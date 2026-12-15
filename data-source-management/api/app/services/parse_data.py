import warnings

import logging

from models.parser_json import ParserJsonValidate
from timeio.parser import PandasParser, JsonParser, CsvParser
from timeio.errors import ParsingWarning
from models.parser import ParsedDataResponse
from models.parser_csv import ParserCsvValidate

logger = logging.getLogger("app.services.parse_data")


def validate_csv_parser_settings_with_data(
    settings: ParserCsvValidate, raw_data: str
) -> ParsedDataResponse:
    return parse_data_with_parser(get_csv_parser_by_settings(settings), raw_data)


def validate_json_parser_settings_with_data(
    settings: ParserJsonValidate, raw_data: str
) -> ParsedDataResponse:
    return parse_data_with_parser(get_json_parser_by_settings(settings), raw_data)


def get_csv_parser_by_settings(settings: ParserCsvValidate) -> CsvParser:
    translated_settings = {
        "decimal": ".",
        "delimiter": settings.delimiter,
        "skipfooter": settings.footlines_to_exclude,
        "timestamp_columns": [
            {"column": x.column, "format": x.timestamp_format}
            for x in settings.timestamp_columns
        ],
        "headlines_to_exclude": settings.headlines_to_exclude,
        "footlines_to_exclude": settings.footlines_to_exclude,
        "timezone": settings.timezone,
        "comment": settings.comment,
        "header": settings.header,
        "pandas_read_csv": settings.pandas_read_csv,
    }
    return CsvParser(translated_settings)


def get_json_parser_by_settings(settings: ParserJsonValidate) -> JsonParser:
    translated_settings = {
        "comment": settings.comment,
        "timestamp_keys": [
            {"key": x.key, "format": x.format} for x in settings.timestamp_keys
        ],
        "excluded_keys": settings.excluded_keys,
        "measurement_key": settings.measurement_key,
        "timezone": settings.timezone,
    }
    return JsonParser(translated_settings)


def parse_data_with_parser(parser: PandasParser, raw_data: str):
    with warnings.catch_warnings(record=True) as caught_warnings:
        warnings.simplefilter("always", ParsingWarning)

        try:
            df = parser.do_parse(raw_data.strip(), "project", "thing")
        except Exception as e:
            logger.error("Error: %s", e, exc_info=True)
            return ParsedDataResponse(
                data=[],
                error=str(e),
                is_valid=False,
                warnings=[str(w.message) for w in caught_warnings],
            )

        print(df)

    return ParsedDataResponse(
        data=df.reset_index().to_dict(orient="records"),
        error="",
        is_valid=True,
        warnings=[str(w.message) for w in caught_warnings],
    )
