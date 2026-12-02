import type { IngestVariant } from '@/services/types';

const EXTERNAL_API_DEFINITIONS: Omit<IngestVariant, 'path'>[] = [
  {
    name: 'bosch',
    label: 'Bosch IoT Insights',
    docsUrl: 'https://bosch-iot-insights.com/ui/pages/api/mongodb-query/latest',
  },
  {
    name: 'dwd',
    label: 'Deutscher Wetterdienst',
    docsUrl: 'https://brightsky.dev/docs/#/operations/getWeather',
  },
  {
    name: 'nm',
    label: 'Neutron Monitor',
    docsUrl: 'https://www.nmdb.eu/nest/help.php#howto',
  },
  {
    name: 'myatmosphere',
    label: 'Palas MyAtmosphere Device Measurements',
    docsUrl: 'https://api.my-atmosphere.cloud/swagger/index.html',
  },
  { name: 'sensoto', label: 'Sensoto' },
  { name: 'tsystems', label: 'T-Systems' },
  {
    name: 'ttn',
    label: 'The Things Network',
    docsUrl: 'https://www.thethingsindustries.com/docs/api/',
  },
  {
    name: 'uba',
    label: 'Umweltbundesamt (UBA) Air Data',
    docsUrl: 'https://luftdaten.umweltbundesamt.de/api/air-data/v3/doc/',
  },
  { name: 'zentra', label: 'Zentra' },
];

export const EXTERNAL_APIS: IngestVariant[] = EXTERNAL_API_DEFINITIONS.map((api) => ({
  ...api,
  path: `/ingest/new/external-api/${api.name}`,
}));

export function externalApiLabel(name: string): string | undefined {
  return EXTERNAL_APIS.find((api) => api.name === name)?.label;
}
