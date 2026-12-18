from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType

from src.spark.dataset_config import DatasetConfig


def normalize_strings(df: DataFrame) -> DataFrame:
    """Remove unnecessary whitespace from business string fields."""

    for field in df.schema.fields:
        if (
            isinstance(field.dataType, StringType)
            and not field.name.startswith("_")
        ):
            df = df.withColumn(
                field.name,
                F.trim(F.col(field.name)),
            )

    return df


def missing_value_condition(
    df: DataFrame,
    column: str,
):
    """Detect null and empty required values."""

    condition = F.col(column).isNull()

    if isinstance(
        df.schema[column].dataType,
        StringType,
    ):
        condition = condition | (
            F.trim(F.col(column)) == ""
        )

    return condition


def validate_dataset(
    df: DataFrame,
    config: DatasetConfig,
) -> tuple[DataFrame, DataFrame]:
    """Validate records using dataset-specific configuration."""

    expected_columns = set(
        config.required_columns
    ) | set(config.primary_keys)

    missing_columns = expected_columns - set(df.columns)

    if missing_columns:
        raise ValueError(
            f"{config.name}: Missing columns: "
            f"{sorted(missing_columns)}"
        )

    df = normalize_strings(df)

    rejection_conditions = []
        # Include dataset-specific business validation results
    if "_business_rejection_reason" in df.columns:

        rejection_conditions.append(
            F.when(
                F.col("_business_rejection_reason") != "",
                F.col("_business_rejection_reason"),
            )
        )

    # Validate required columns
    for column in config.required_columns:

        rejection_conditions.append(
            F.when(
                missing_value_condition(df, column),
                F.lit(f"Missing required field: {column}"),
            )
        )

    # Validate primary and composite keys
    if config.primary_keys:

        invalid_key = F.lit(False)

        for column in config.primary_keys:

            invalid_key = invalid_key | (
                missing_value_condition(df, column)
            )

        rejection_conditions.append(
            F.when(
                invalid_key,
                F.lit("Missing primary key"),
            )
        )

        key_window = Window.partitionBy(
            *config.primary_keys
        )

        df = df.withColumn(
            "_key_count",
            F.count(F.lit(1)).over(key_window),
        )

        rejection_conditions.append(
            F.when(
                (~invalid_key)
                & (F.col("_key_count") > 1),
                F.lit("Duplicate primary key"),
            )
        )

    # Combine all rejection reasons
    if rejection_conditions:

        df = df.withColumn(
            "rejection_reason",
            F.concat_ws(
                "; ",
                *rejection_conditions,
            ),
        )

    else:

        df = df.withColumn(
            "rejection_reason",
            F.lit(""),
        )

    # Separate valid and rejected records
    clean = (
        df.filter(
            F.col("rejection_reason") == ""
        )
        .drop(
           "_key_count",
           "rejection_reason",
           "_business_rejection_reason",
        )
    )

    rejected = (
        df.filter(
            F.col("rejection_reason") != ""
        )
        .drop("_key_count")
    )

    return clean, rejected


def calculate_quality_metrics(
    source: DataFrame,
    clean: DataFrame,
    rejected: DataFrame,
    dataset_name: str,
) -> dict:
    """Calculate quality metrics and reconcile records."""

    source_count = source.count()
    clean_count = clean.count()
    rejected_count = rejected.count()

    reconciled = (
        source_count
        == clean_count + rejected_count
    )

    if not reconciled:
        raise ValueError(
            f"Record reconciliation failed: "
            f"{dataset_name}"
        )

    quality_rate = (
        round(
            clean_count / source_count * 100,
            2,
        )
        if source_count > 0
        else 0.0
    )

    return {
        "dataset": dataset_name,
        "source_records": source_count,
        "valid_records": clean_count,
        "rejected_records": rejected_count,
        "quality_rate": quality_rate,
        "reconciled": reconciled,
    }