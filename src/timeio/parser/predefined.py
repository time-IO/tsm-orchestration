"""Current predefined parser support and UI recommendations."""

# Only TrueLog100 is currently supported for predefined file ingestion.
FILE_INGEST_PREDEFINED_PARSERS = ("truelog100",)

PREDEFINED_PARSER_RECOMMENDATIONS = {
    "mqtt": ("campbell_cr6", "ydoc_ml417", "chirpstack_generic", "quaesta"),
    "file": FILE_INGEST_PREDEFINED_PARSERS,
}
