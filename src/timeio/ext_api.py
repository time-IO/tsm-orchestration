import requests
import json
import base64
import re

from abc import ABC, abstractmethod
from urllib.parse import urlparse, quote
from datetime import datetime, timezone, timedelta

from timeio.feta import Thing
from timeio.typehints import MqttPayload
from timeio.crypto import decrypt, get_crypt_key


class NoHttpsError(Exception):
    pass


class ExtApiRequestError(Exception):
    def __init__(self, msg, status_code=None, response=None):
        self.msg = f"{msg}. Status code: {status_code}" if status_code else msg
        self.response = response
        super().__init__(self.msg)


class ExtApiPartialResult(Exception):
    """Some requests failed; `data` holds what was fetched successfully."""

    def __init__(self, msg, data):
        self.msg = msg
        self.data = data
        super().__init__(msg)


class ExtApiSyncer(ABC):
    @abstractmethod
    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        raise NotImplementedError

    @abstractmethod
    def do_parse(self, api_response) -> dict:
        raise NotImplementedError

    @staticmethod
    def result_value(result_type, value):
        """Return ``value`` shaped for its result column.

        The db-api ``result_json`` column is typed ``Json[Any]`` and expects a
        JSON *string*, not a python object. All other result columns take the
        raw value. Mirrors how ``parameters`` is already ``json.dumps``-ed.
        """
        if result_type == 2:
            return json.dumps(value)
        return value

    @staticmethod
    def normalize_datetime(dt_str):
        """Parse a datetime string in any supported input format and return it
        as an ISO-8601 UTC string ('%Y-%m-%dT%H:%M:%SZ').

        Producers of the sync message are inconsistent: the DSM API sends a
        space-separated datetime ('%Y-%m-%d %H:%M:%S') while the cron wrapper
        (mqtt_sync_wrapper) sends ISO-8601 with 'T...Z'. Accept both.
        """
        formats = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%SZ",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(dt_str, fmt).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                pass
        raise ValueError(f"Unsupported datetime format: {dt_str}")


def request_with_handling(method, url, timeout=(10, 60), **kwargs):
    try:
        response = requests.request(method, url, timeout=timeout, **kwargs)
        response.raise_for_status()
        return response
    except requests.exceptions.HTTPError as e:
        status_code = e.response.status_code
        if status_code == 401:
            raise ExtApiRequestError(
                f"Unauthorized for url {url}", status_code, e.response
            )
        elif status_code == 403:
            raise ExtApiRequestError("Forbidden", status_code, e.response)
        else:
            raise ExtApiRequestError("HTTP request failed", status_code, e.response)
    except requests.exceptions.RequestException as e:
        msg = re.sub(r"(token=)[^&\s'\"]+", r"\1***", str(e))
        raise ExtApiRequestError(f"Network error: {msg}")


def dynamic_parameter_mapping(v):
    if isinstance(v, bool):
        return 3
    elif isinstance(v, (int, float)):
        return 0
    elif isinstance(v, str):
        return 1
    elif isinstance(v, dict):
        return 2
    else:
        raise ExtApiRequestError(
            f"Could not map parameter type of {repr(v)} to number, string, boolean or json!"
        )


def unix_ts_to_str(ts_unix: int) -> str:
    """Convert unix timestamp to datetime string"""
    dt = datetime.fromtimestamp(ts_unix, tz=timezone.utc)
    ts_str = dt.strftime("%Y-%m-%d %H:%M:%S%z")
    return ts_str


RESULT_TYPE_MAPPING = {
    0: "result_number",
    1: "result_string",
    2: "result_json",
    3: "result_boolean",
}


class BoschApiSyncer(ExtApiSyncer):

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        dt_from = self.normalize_datetime(content["datetime_from"])
        dt_to = self.normalize_datetime(content["datetime_to"])
        server_url = (
            f"{settings['endpoint']}/{settings['sensor_id']}/" f"{dt_from}/{dt_to}"
        )
        if urlparse(server_url).scheme != "https":
            raise NoHttpsError(f"{server_url} is not https")
        password = decrypt(settings["bosch_password"], get_crypt_key())
        headers = {
            "Authorization": f"{self.basic_auth(settings['bosch_username'], password)}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        response = request_with_handling("GET", server_url, headers=headers)

        return response.json()

    def do_parse(self, api_response):
        bodies = []
        for entry in api_response:
            obs = entry["payload"]
            source = {
                "sensor_id": obs.pop("deviceID") if "deviceID" in obs else "not found",
                "observation_type": obs.pop("Type"),
            }
            if "LocalTime" in obs:
                obs.pop("LocalTime", None)  # Remove LocalTime if present
            if "IMEI" in obs:
                obs["IMEI"] = int(obs["IMEI"])  # Convert IMEI to int if present
            timestamp = obs.pop("UTC")
            for parameter, value in obs.items():
                if value is not None:
                    body = {
                        "result_time": timestamp,  # string is tz aware with UTC: "%Y-%m-%dT%H:%M:%S.%fZ"
                        "result_type": 0,
                        "datastream_pos": parameter,
                        "result_number": value,
                        "parameters": json.dumps(
                            {"origin": "bosch_data", "column_header": source}
                        ),
                    }
                    bodies.append(body)
        return bodies

    @staticmethod
    def basic_auth(username, password):
        credential = f"{username}:{password}"
        b_encoded_credential = base64.b64encode(credential.encode("ascii")).decode(
            "ascii"
        )
        return f"Basic {b_encoded_credential}"


class TsystemsApiSyncer(ExtApiSyncer):
    tsystems_base_url = (
        "https://moc.caritc.de/sensorstation-management/api/measurements/average"
    )
    tsytems_auth_url = (
        "https://lcmm.caritc.de/auth/realms/lcmm/protocol/openid-connect/token"
    )

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        dt_from = self.normalize_datetime(content["datetime_from"])
        dt_to = self.normalize_datetime(content["datetime_to"])
        pw_dec = decrypt(settings["tsystems_password"], get_crypt_key())
        bearer_token = self.get_bearer_token(settings["tsystems_username"], pw_dec)
        headers = {"Accept": "*/*", "Authorization": f"Bearer {bearer_token}"}
        params = {
            "aggregationTime": "FINEST",
            "aggregationValues": "ALL_FIELDS",
            "from": dt_from,
            "to": dt_to,
        }
        response = request_with_handling(
            "GET",
            f'{self.tsystems_base_url}/{settings["group"]}/{settings["station_id"]}',
            headers=headers,
            params=params,
        )
        return response.json()

    def do_parse(self, api_response):
        bodies = []
        for entry in api_response:
            source = {
                "sensor_id": entry.pop("deviceId"),
                "location_id": entry.pop("locationId"),
                "aggregation_time": "hourly",
            }
            timestamp = entry.pop("sendTimestamp")
            for parameter, value in entry.items():
                # T-Systems attaches a per-field quality summary object
                # (e.g. {"PM10": {"status": "VALID", ...}, ...}) alongside the
                # scalar measurements. It is batch metadata, not an observation,
                # so skip it instead of storing it as its own datastream.
                if isinstance(value, dict):
                    continue
                if value is not None:
                    result_type = dynamic_parameter_mapping(value)
                    body = {
                        "result_time": unix_ts_to_str(
                            timestamp
                        ),  # unix ts is converted to UTC datetime string
                        "result_type": result_type,
                        RESULT_TYPE_MAPPING[result_type]: value,
                        "datastream_pos": parameter,
                        "parameters": json.dumps(
                            {"origin": "tsystems_data", "column_header": source}
                        ),
                    }
                    bodies.append(body)

        return bodies

    def get_bearer_token(self, username: str, password: str) -> str:
        """Get bearer token for API authentication"""
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }
        payload = {
            "client_id": "lcmm",
            "grant_type": "password",
            "username": username,
            "password": password,
        }
        response = request_with_handling(
            "POST", self.tsytems_auth_url, headers=headers, data=payload
        )
        return response.json()["access_token"]


class UbaApiSyncer(ExtApiSyncer):
    uba_componsents_url = (
        "https://www.umweltbundesamt.de/api/air_data/v3/components/json"
    )
    uba_scopes_url = "https://www.umweltbundesamt.de/api/air_data/v3/scopes/json"
    uba_limits_url = "https://www.umweltbundesamt.de/api/air_data/v3/measures/limits"
    uba_measures_url = "https://www.umweltbundesamt.de/api/air_data/v3/measures/json"
    uba_airquality_url = (
        "https://www.umweltbundesamt.de/api/air_data/v3/airquality/json"
    )

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        station_id = settings["station_id"]
        date_from, time_from, date_to, time_to = self.parse_timeranges(
            content["datetime_from"], content["datetime_to"]
        )
        components, scopes = self.get_components_and_scopes()
        measure_data = self.combine_measure_responses(
            station_id, date_from, date_to, time_from, time_to, components, scopes
        )
        aqi_data = self.get_airquality_data(
            station_id, date_from, date_to, time_from, time_to, components
        )
        return {
            "measure_data": measure_data,
            "aqi_data": aqi_data,
            "station_id": station_id,
        }

    def do_parse(self, api_response):
        parsed_measure_data = self.parse_measure_data(
            api_response["measure_data"], api_response["station_id"]
        )
        parsed_aqi_data = self.parse_aqi_data(
            api_response["aqi_data"], api_response["station_id"]
        )
        return parsed_measure_data + parsed_aqi_data

    @staticmethod
    def parse_timeranges(dt_from_str, dt_to_str):
        dt_from = datetime.strptime(dt_from_str, "%Y-%m-%d %H:%M:%S")
        dt_to = datetime.strptime(dt_to_str, "%Y-%m-%d %H:%M:%S")
        date_from = dt_from.date().strftime("%Y-%m-%d")
        time_from = dt_from.hour
        date_to = dt_to.date().strftime("%Y-%m-%d")
        time_to = dt_to.hour
        return date_from, time_from, date_to, time_to

    @staticmethod
    def adjust_datetime(datetime_str: str) -> str:
        """UBA API returns datetime format with hours from 1 to 24 so it
        has to be parsed for timeIO DB API
        """
        date = datetime.strptime(datetime_str[0:10], "%Y-%m-%d")
        date_adjusted = date + timedelta(days=1)

        return date_adjusted.strftime("%Y-%m-%d %H:%M:%S")

    def get_components_and_scopes(self):
        """Get components (i.e measured quantites) and scopes
        (aggregation infos) for later mapping
        """
        response_components = request_with_handling("GET", self.uba_componsents_url)
        response_scopes = request_with_handling("GET", self.uba_scopes_url)
        components = {
            int(v[0]): v[1]
            for k, v in response_components.json().items()
            if k not in ["count", "indices"]
        }
        scopes = {
            int(v[0]): v[1]
            for k, v in response_scopes.json().items()
            if k not in ["count", "indices"]
        }
        return components, scopes

    def get_station_info(self, station_id: str) -> list:
        """Get all available components and scope combinations of a given
        station
        """
        station_info = list()
        response = request_with_handling("GET", self.uba_limits_url)
        response_json = response.json()["data"]
        for k, v in response_json.items():
            if v[2] == station_id:
                station_info.append({"scope": int(v[0]), "component": int(v[1])})
        return station_info

    def request_measure_endpoint(
        self,
        station_id: str,
        component_id: int,
        scope_id: int,
        date_from: str,
        date_to: str,
        time_from: int,
        time_to: int,
    ) -> dict:
        """Request uba api measure endpoint for a given component and scope
        and a given time range
        """
        params = {
            "date_from": date_from,
            "date_to": date_to,
            "time_from": time_from,
            "time_to": time_to,
            "station": station_id,
            "component": component_id,
            "scope": scope_id,
        }
        response = request_with_handling(
            "GET",
            self.uba_measures_url,
            params=params,
        )
        response_json = response.json()
        if response_json["data"]:
            return response_json["data"][station_id]
        else:
            return response_json["data"]

    def combine_measure_responses(
        self,
        station_id: str,
        date_from: str,
        date_to: str,
        time_from: int,
        time_to: int,
        components: dict,
        scopes: dict,
    ) -> list:
        """Combine uba respones for all component/scope combinations into
        one object
        """
        measure_data = list()
        station_info = self.get_station_info(station_id)
        for entry in station_info:
            response = self.request_measure_endpoint(
                station_id,
                entry["component"],
                entry["scope"],
                date_from,
                date_to,
                time_from,
                time_to,
            )
            for k, v in response.items():
                measure_data.append(
                    {
                        "timestamp": v[3],
                        "value": v[2],
                        "measure": f"{components[entry['component']]} {scopes[entry['scope']]}",
                    }
                )
        return measure_data

    @staticmethod
    def cet_to_utc(dt_string):
        # timestamps from UBA API /json endpoints are tz aware with tz "MEZ" (CET)
        dt = datetime.strptime(dt_string, "%Y-%m-%d %H:%M:%S")
        dt_cet = dt.replace(tzinfo=timezone(timedelta(hours=1)))
        dt_utc = dt_cet.astimezone(timezone.utc)

        return dt_utc.isoformat()

    def parse_measure_data(self, measure_data: list, station_id: str) -> list:
        """Creates POST body from combined uba measures data"""
        bodies = []
        source = {
            "uba_station_id": station_id,
            "endpoint": "/measures",
        }
        for entry in measure_data:
            if entry["timestamp"][11:13] == "24":
                entry["timestamp"] = self.adjust_datetime(entry["timestamp"])
            if entry["value"] is not None:
                body = {
                    "result_time": self.cet_to_utc(entry["timestamp"]),  # CET to UTC
                    "result_type": 0,
                    "result_number": entry["value"],
                    "datastream_pos": entry["measure"],
                    "parameters": json.dumps(
                        {"origin": "uba_data", "column_header": source}
                    ),
                }
                bodies.append(body)
        return bodies

    def get_airquality_data(
        self,
        station_id: str,
        date_from: str,
        date_to: str,
        time_from: int,
        time_to: int,
        components: dict,
    ) -> list:
        """Request uba api airquality endpoint for a given station_id and
        time range
        """
        params = {
            "date_from": date_from,
            "date_to": date_to,
            "time_from": time_from,
            "time_to": time_to,
            "station": station_id,
        }
        response = request_with_handling("GET", self.uba_airquality_url, params=params)
        response_json = response.json()
        if not response_json["data"]:
            return []

        response_data = response_json["data"][station_id]
        aqi_data = []
        for k, v in response_data.items():
            pollutant_info = list()
            for i in range(3, len(v)):
                entry = {"component": components[v[i][0]], "airquality_index": v[i][2]}
                pollutant_info.append(entry)
            aqi_data.append(
                {
                    "timestamp": v[0],
                    "airquality_index": v[1],
                    "data_complete": v[2],
                    "pollutant_info": pollutant_info,
                }
            )
        return aqi_data

    def parse_aqi_data(self, aqi_data: list, station_id: str) -> list:
        """Creates POST body from uba air quality data"""
        bodies = []
        for entry in aqi_data:
            source = {
                "uba_station_id": station_id,
                "endpoint": "/airquality",
                "pollutant_info": entry["pollutant_info"],
            }
            if entry["timestamp"][11:13] == "24":
                entry["timestamp"] = self.adjust_datetime(entry["timestamp"])
            if entry["airquality_index"] is not None:
                body = {
                    "result_time": self.cet_to_utc(entry["timestamp"]),  # CET to UTC
                    "result_type": 0,
                    "result_number": entry["airquality_index"],
                    "datastream_pos": "AQI",
                    "parameters": json.dumps(
                        {"origin": "uba_data", "column_header": source}
                    ),
                }
                bodies.append(body)
        return bodies


class DwdApiSyncer(ExtApiSyncer):
    PARAMETER_MAPPING = {
        "cloud_cover": 0,
        "condition": 1,
        "dew_point": 0,
        "icon": 1,
        "precipitation": 0,
        "precipitation_probability": 0,
        "precipitation_probability_6h": 0,
        "pressure_msl": 0,
        "relative_humidity": 0,
        "solar": 0,
        "sunshine": 0,
        "temperature": 0,
        "visibility": 0,
        "wind_direction": 0,
        "wind_speed": 0,
        "wind_gust_direction": 0,
        "wind_gust_speed": 0,
    }
    brightsky_base_url = "https://api.brightsky.dev/weather"

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        params = {
            "dwd_station_id": settings["station_id"],
            "date": content["datetime_from"],
            "last_date": content["datetime_to"],
            "units": "dwd",
        }
        response = request_with_handling("GET", self.brightsky_base_url, params=params)
        return response.json()

    def do_parse(self, api_response):
        observation_data = api_response["weather"]
        source = api_response["sources"][0]
        bodies = []
        for obs in observation_data:
            timestamp = obs.pop("timestamp")
            obs.pop("fallback_source_ids", None)
            obs.pop("source_id", None)
            for parameter, value in obs.items():
                if value is not None:
                    result_type = self.PARAMETER_MAPPING[parameter]
                    body = {
                        "result_time": timestamp,  # ts is tz aware with UTC: "%Y-%m-%dT%H:%M:%S%z"
                        "result_type": result_type,
                        "datastream_pos": parameter,
                        RESULT_TYPE_MAPPING[result_type]: self.result_value(
                            result_type, value
                        ),
                        "parameters": json.dumps(
                            {"origin": "dwd_data", "column_header": source}
                        ),
                    }
                    bodies.append(body)
        return bodies


class TtnApiSyncer(ExtApiSyncer):
    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        url = settings["endpoint_uri"]
        if urlparse(url).scheme != "https":
            raise NoHttpsError(f"{url} is not https")
        api_key_dec = decrypt(settings["api_key"], get_crypt_key())
        res = request_with_handling(
            "GET",
            url,
            headers={
                "Authorization": f"Bearer {api_key_dec}",
                "Accept": "text/event-stream",
            },
        )
        try:
            entries = json.loads(self.cleanup_json(res.text))
        except json.JSONDecodeError as exc:
            requests_made = " -> ".join(
                f"{urlparse(response.request.url).path or '/'} ({response.status_code})"
                for response in [*res.history, res]
            )
            raise ExtApiRequestError(
                "Expected newline-delimited JSON from TTN Storage Integration. "
                f"Configured path: {urlparse(url).path or '/'}. "
                f"HTTP request paths and statuses: {requests_made}."
            ) from exc

        decoded = []
        for entry in entries:
            try:
                msg = entry["result"]["uplink_message"]
            except (KeyError, TypeError) as exc:
                raise ExtApiRequestError("Expected TTN uplink records.") from exc
            if msg.get("decoded_payload") is not None:
                decoded.append(entry)

        data = {"response": decoded, "url": url}
        skipped = len(entries) - len(decoded)
        if skipped:
            warning = (
                f"Skipped {skipped} of {len(entries)} TTN uplinks without "
                "decoded_payload. Check the TTN payload formatter."
            )
            if not decoded:
                raise ExtApiRequestError(warning)
            raise ExtApiPartialResult(warning, data)
        return data

    def do_parse(self, api_response):
        bodies = []
        for entry in api_response["response"]:
            msg = entry["result"]["uplink_message"]
            timestamp = msg["received_at"]
            values = msg["decoded_payload"]
            for k, v in values.items():
                if v is not None:
                    result_type = dynamic_parameter_mapping(v)
                    body = {
                        "result_time": timestamp,  # tz aware with UTC: "%Y-%m-%dT%H:%M:%S.%fZ"
                        "result_type": result_type,
                        "datastream_pos": k,
                        RESULT_TYPE_MAPPING[result_type]: self.result_value(
                            result_type, v
                        ),
                        "parameters": json.dumps(
                            {"origin": api_response["url"], "column_header": k}
                        ),
                    }
                    bodies.append(body)
        return bodies

    @staticmethod
    def cleanup_json(string: str) -> str:
        """Wrap TTN's newline-delimited records in a JSON array."""
        rep = ",".join(line for line in string.splitlines() if line.strip())
        return f"[{rep}]".strip()


class NmApiSyncer(ExtApiSyncer):
    nm_base_url = "http://www.nmdb.eu/nest/draw_graph.php"

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        start_date = datetime.strptime(content["datetime_from"], "%Y-%m-%d %H:%M:%S")
        end_date = datetime.strptime(content["datetime_to"], "%Y-%m-%d %H:%M:%S")
        params = {
            "wget": 1,
            "stations[]": settings["station_id"],
            "tabchoice": "revori",
            "dtype": "corr_for_efficiency",
            "tresolution": settings["time_resolution_in_minutes"],
            "force": 1,
            "date_choice": "bydate",
            "start_year": {start_date.year},
            "start_month": {start_date.month},
            "start_day": {start_date.day},
            "start_hour": {start_date.hour},
            "start_min": {start_date.min},
            "end_year": {end_date.year},
            "end_month": {end_date.month},
            "end_day": {end_date.day},
            "end_hour": {end_date.hour},
            "end_min": {end_date.min},
            "yunits": 0,
        }
        res = request_with_handling("GET", self.nm_base_url, params=params)
        rows = [
            r.split(";") for r in re.findall(r"^\d.*", res.text, flags=re.MULTILINE)
        ]
        return {
            "response_data": rows,
            "station_id": settings["station_id"],
            "resolution": settings["time_resolution_in_minutes"],
        }

    def do_parse(self, api_response):
        bodies = []
        header = {
            "sensor_id": api_response["station_id"],
            "resolution": api_response["resolution"],
            "nm_api_url": self.nm_base_url,
        }
        for timestamp, value in api_response["response_data"]:
            ts_dt = datetime.strptime(
                timestamp, "%Y-%m-%d %H:%M:%S"
            )  # ts is UTC but not tz aware yet
            ts_tz = ts_dt.replace(
                tzinfo=timezone.utc
            )  # make ts UTC aware before DB insert
            if value is not None:
                bodies.append(
                    {
                        "result_time": ts_tz,
                        "result_type": 0,
                        "datastream_pos": api_response["station_id"],
                        "result_number": float(value),
                        "parameters": json.dumps(
                            {"origin": "nm_data", "column_header": header}
                        ),
                    }
                )
        return bodies


class SensotoApiSyncer(ExtApiSyncer):
    organizations_url = "https://api.sensoto.io/v1/organizations"
    default_organization = "open"

    @staticmethod
    def _seg(value) -> str:
        """Make a value safe for use as a single URL path segment."""
        value = str(value)
        if value in {"", ".", ".."}:
            raise ExtApiRequestError(f"Invalid Sensoto path segment: {value!r}")
        return quote(value, safe="")

    def _networks_url(self, organization):
        return f"{self.organizations_url}/{self._seg(organization)}/networks"

    @staticmethod
    def _iso(value: str) -> str:
        """Sensoto requires ISO-8601; the DSM trigger sends 'YYYY-MM-DD HH:MM:SS' (UTC)."""
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _error_msg(e: ExtApiRequestError, token: str | None) -> str:
        """Append Sensoto's JSON `message` (only that field) to the error."""
        try:
            detail = str(e.response.json()["message"])
        except Exception:
            return e.msg
        if token:
            detail = detail.replace(token, "***")
        detail = re.sub(r"(token=)[^&\s'\"]+", r"\1***", detail)[:200]
        return f"{e.msg} ({detail})"

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        network, device = (
            settings["network"],
            settings["device"],
        )
        organization = settings.get("organization") or self.default_organization
        networks_url = self._networks_url(organization)
        net, dev = self._seg(network), self._seg(device)

        auth_params = {}
        if token_enc := settings.get("token"):
            auth_params["token"] = decrypt(token_enc, get_crypt_key())

        try:
            sensors = self.get_sensors(
                network, device, auth_params, organization=organization
            )
        except ExtApiRequestError as e:
            msg = self._error_msg(e, auth_params.get("token"))
            raise ExtApiRequestError(
                f"Sensoto device '{device}': fetching sensor list failed: {msg}"
            )
        api_response = list()
        failed = list()
        params = {
            "start": self._iso(content["datetime_from"]),
            "end": self._iso(content["datetime_to"]),
            "timeFormat": "interval",
            **auth_params,
        }
        for sensor in sensors:
            try:
                res = request_with_handling(
                    "GET",
                    f"{networks_url}/{net}/devices/{dev}/sensors/{self._seg(sensor)}/measurements/raw",
                    params=params,
                )
            except ExtApiRequestError as e:
                failed.append(
                    f"'{sensor}': {self._error_msg(e, auth_params.get('token'))}"
                )
                continue
            api_data = res.json()
            for i in api_data:
                i["sensor"] = sensor
                i["network"] = network
                i["device"] = device
            api_response.extend(api_data)

        if failed:
            msg = (
                f"Sensoto device '{device}': {len(failed)} of {len(sensors)} "
                f"sensors failed: " + "; ".join(failed)
            )
            if len(failed) == len(sensors):
                raise ExtApiRequestError(msg)
            raise ExtApiPartialResult(msg, api_response)
        return api_response

    def do_parse(self, api_response):
        bodies = []
        for entry in api_response:
            source = {
                "sensoto_network": entry.pop("network"),
                "sensoto_device": entry.pop("device"),
            }
            body = {
                "result_time": entry["end"],  # tz aware with UTC: "%Y-%m-%dT%H:%MZ"
                "result_type": 0,
                "datastream_pos": entry["sensor"],
                "result_number": entry["v"],
                "parameters": json.dumps(
                    {"origin": "sensoto_data", "column_header": source}
                ),
            }
            bodies.append(body)

        return bodies

    def get_sensors(self, network, device, params=None, organization=None):
        networks_url = self._networks_url(organization or self.default_organization)
        net, dev = self._seg(network), self._seg(device)
        sensors_resp = request_with_handling(
            "GET",
            f"{networks_url}/{net}/devices/{dev}/sensors",
            params=params,
        )
        return [i["name"] for i in sensors_resp.json()["items"]]


class ZentraApiSyncer(ExtApiSyncer):
    base_url = "https://zentracloud.com/api/v3/get_readings/"

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        params = {
            "device_sn": settings["device_sn"],
            "start_date": content["datetime_from"],
            "end_date": content["datetime_to"],
            "output_format": "json",
            "per_page": 2000,
        }
        token = f"Token {decrypt(settings['api_key'], get_crypt_key())}"
        headers = {"Authorization": token}
        response = request_with_handling(
            "GET", self.base_url, params=params, headers=headers
        )

        return response.json()

    def do_parse(self, api_response):
        bodies = []
        for param, v in api_response["data"].items():
            data = v[0]
            source = {
                "device_name": data["metadata"]["device_name"],
                "sensor_name": data["metadata"]["sensor_name"],
                "units": data["metadata"]["units"].lstrip(),
            }
            for entry in data["readings"]:
                if entry["value"] is not None:
                    result_type = dynamic_parameter_mapping(entry["value"])
                    body = {
                        "result_time": unix_ts_to_str(
                            entry["timestamp_utc"]
                        ),  # timestamp is UTC aware
                        "result_type": result_type,
                        RESULT_TYPE_MAPPING[result_type]: entry["value"],
                        "datastream_pos": param,
                        "parameters": json.dumps(
                            {"origin": "zentra_api", "column_header": source},
                            ensure_ascii=False,
                        ),
                    }
                    bodies.append(body)
        return bodies


class MyAtmosphereApiSyncer(ExtApiSyncer):
    base_url = "https://api.my-atmosphere.cloud/api"
    # API maximum for $top on the customer endpoint
    page_size = 50000
    non_data_fields = frozenset({"timestamp", "saved_at", "serial_number"})

    def fetch_api_data(self, thing: Thing, content: MqttPayload.SyncExtApiT):
        settings = thing.ext_api.settings
        customer = quote(str(settings["customer_id"]), safe="")
        serial = str(settings["serial_number"])
        url = (
            f"{self.base_url}/customers/{customer}"
            f"/devices/{quote(serial, safe='')}/measurements"
        )
        dt_from = self.normalize_datetime(content["datetime_from"])
        dt_to = self.normalize_datetime(content["datetime_to"])
        headers = {"Api-Key": decrypt(settings["api_key"], get_crypt_key())}
        # without $orderby/$top the API returns only the newest 50 rows
        params = {
            "$filter": f"timestamp ge {dt_from} and timestamp lt {dt_to}",
            "$orderby": "timestamp asc",
            "$top": self.page_size,
            "$count": "true",
        }
        records = []
        while True:
            res = request_with_handling(
                "GET", url, params={**params, "$skip": len(records)}, headers=headers
            )
            page = res.json()
            for rec in page:
                rec["serial_number"] = serial
            records.extend(page)
            # prefer Total-Count so a silently lower server cap can't truncate
            total = res.headers.get("Total-Count")
            if total is not None:
                done = len(records) >= int(total)
            else:
                done = len(page) < self.page_size
            if not page or done:
                return records

    def do_parse(self, api_response):
        bodies = []
        for rec in api_response:
            source = {"serial_number": rec["serial_number"]}
            for field, value in rec.items():
                if field in self.non_data_fields or value is None:
                    continue
                result_type = dynamic_parameter_mapping(value)
                bodies.append(
                    {
                        "result_time": rec["timestamp"],
                        "result_type": result_type,
                        RESULT_TYPE_MAPPING[result_type]: self.result_value(
                            result_type, value
                        ),
                        "datastream_pos": field,
                        "parameters": json.dumps(
                            {"origin": "myatmosphere_api", "column_header": source}
                        ),
                    }
                )
        return bodies
