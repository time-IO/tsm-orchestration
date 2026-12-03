import type { AxiosResponse } from 'axios';
import type {
  CsvParserUpdate,
  CsvParserPublic,
  CsvParserCreate,
  CsvParserValidate,
} from '@/services/parser_csv/types';
import type {
  JsonParserCreate,
  JsonParserValidate,
  JsonParserPublic,
  JsonParserUpdate,
} from '@/services/parser_json/types';

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface QTableRequestPropPagination {
  sortBy: string;
  descending: boolean;
  page: number;
  rowsPerPage: number;
  rowsNumber?: number;
}

export interface QTableRequestProp {
  pagination: QTableRequestPropPagination;
}

export type DefaultFilter = {
  name: string | undefined;
  permission_group_id: number | undefined;
  date_from: string | undefined;
  date_to: string | undefined;
  uuid: string | undefined;
  functions?: string[] | undefined;
};

export type IngestFilter = DefaultFilter & {
  ingest_type: string | undefined;
};

export type IngestExternalApiFilter = DefaultFilter & {
  api_type: string | undefined;
};

export type ParserFilter = DefaultFilter & {
  parser_type: string | undefined;
};

export interface IngestApiService<TPublic, TPayloadCreate, TPayloadUpdate> {
  getList(
    pagination: QTableRequestPropPagination,
    filters: DefaultFilter,
  ): Promise<AxiosResponse<PaginatedResponse<TPublic>>>;
  getOne(id: number): Promise<AxiosResponse<TPublic>>;
  create(payload: TPayloadCreate): Promise<AxiosResponse<TPublic>>;
  update(id: number, payload: TPayloadUpdate): Promise<AxiosResponse<TPublic>>;
  deleteOne(id: number): Promise<AxiosResponse<void>>;
}

export type ParserPayloadUpdate = CsvParserUpdate | JsonParserUpdate;
export type ParserPayloadCreate = CsvParserCreate | JsonParserCreate;
export type ParserPayloadPublic = CsvParserPublic | JsonParserPublic;
export type ParserPayloadValidate = CsvParserValidate | JsonParserValidate;

export interface ParserApiService<
  TPublic extends ParserPayloadPublic,
  TPayloadCreate extends ParserPayloadCreate,
  TPayloadUpdate extends ParserPayloadUpdate,
  TPayloadValidate extends ParserPayloadValidate,
> extends IngestApiService<TPublic, TPayloadCreate, TPayloadUpdate> {
  validateFile(settings: TPayloadValidate, csvFile: File): Promise<ParsingResult>;
}

export type ParserRead = {
  parser_type: string;
  name: string;
  id: number;
};

export type ParserSelectOption = ParserRead & {
  delimiter?: CsvParserPublic['delimiter'];
  timestamp_columns?: CsvParserPublic['timestamp_columns'];
  timestamp_keys?: JsonParserPublic['timestamp_keys'];
  type?: string;
  header?: number | boolean | null;
};

export type ParsingResult = {
  data: Record<string, unknown>[];
  error: string;
  warnings: string[];
  is_valid: boolean;
};

export type IngestFlowType = 'sftp' | 'ext_sftp' | 'mqtt' | 'ext_mqtt' | 'http' | 'ext_api';

export interface IngestOption {
  name: string;
  label: string;
  description: string;
  flow: IngestFlowType;
  path?: string;
  variants?: IngestVariant[];
  helpText: string;
  chooseIf: string[];
}

export interface IngestCluster {
  name: string;
  icon: string;
  label: string;
  description: string;
  items: IngestOption[];
}

export interface IngestVariant {
  name: string;
  label: string;
  path: string;
  docsUrl?: string;
}
