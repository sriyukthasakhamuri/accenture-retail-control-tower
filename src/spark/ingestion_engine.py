import argparse
import logging
from pathlib import Path

from pyspark.sql import SparkSession, DataFrame
from pyspark.sql import functions as F

from src.spark.dataset_config import (
    DATASET_CONFIG,
    DatasetConfig,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_INPUT = PROJECT_ROOT / "data" / "raw"

DEFAULT_OUTPUT = (
    PROJECT_ROOT / "data" / "spark_output" / "bronze"
)


def create_spark_session() -> SparkSession:

    spark = (
        SparkSession.builder
        .appName("RetailBronzeIngestion")
        .master("local[*]")
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )

    spark.sparkContext.setLogLevel("WARN")

    return spark


def load_dataset(
    spark: SparkSession,
    config: DatasetConfig,
    input_dir: Path,
) -> DataFrame:

    source_path = input_dir / config.filename

    if not source_path.is_file():
        raise FileNotFoundError(
            f"Source file not found: {source_path}"
        )

    logger.info("Loading dataset: %s", config.name)

    df = (
        spark.read
        .option("header", True)
        .option("enforceSchema", False)
        .option("mode", "FAILFAST")
        .option("multiLine", True)
        .option("escape", '"')
        .schema(config.schema)
        .csv(str(source_path))
    )

    return df


def add_ingestion_metadata(
    df: DataFrame,
    config: DatasetConfig,
) -> DataFrame:

    return (
        df
        .withColumn(
            "_ingested_at",
            F.current_timestamp(),
        )
        .withColumn(
            "_source_file",
            F.lit(config.filename),
        )
        .withColumn(
            "_dataset_name",
            F.lit(config.name),
        )
    )


def write_bronze_dataset(
    df: DataFrame,
    config: DatasetConfig,
    output_dir: Path,
) -> None:

    target_path = output_dir / config.name

    (
        df.write
        .mode("overwrite")
        .parquet(str(target_path))
    )

    logger.info(
        "Bronze dataset saved: %s",
        target_path,
    )


def ingest_dataset(
    spark: SparkSession,
    config: DatasetConfig,
    input_dir: Path,
    output_dir: Path,
) -> dict:

    df = load_dataset(
        spark,
        config,
        input_dir,
    )

    source_count = df.count()

    if source_count == 0:
        raise ValueError(
            f"Empty dataset: {config.name}"
        )

    bronze_df = add_ingestion_metadata(
        df,
        config,
    )

    write_bronze_dataset(
        bronze_df,
        config,
        output_dir,
    )

    target_path = output_dir / config.name

    target_count = (
        spark.read
        .parquet(str(target_path))
        .count()
    )

    if source_count != target_count:
        raise ValueError(
            f"Record reconciliation failed: "
            f"{config.name}"
        )

    logger.info(
        "%s | Source: %s | Bronze: %s | PASS",
        config.name,
        source_count,
        target_count,
    )

    return {
        "dataset": config.name,
        "source_records": source_count,
        "bronze_records": target_count,
        "status": "SUCCESS",
    }


def main():

    parser = argparse.ArgumentParser(
        description="Retail Bronze Ingestion Engine"
    )

    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_INPUT,
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT,
    )

    parser.add_argument(
        "--dataset",
        choices=["all", *DATASET_CONFIG.keys()],
        default="all",
    )

    args = parser.parse_args()

    spark = create_spark_session()

    results = []

    try:

        if args.dataset == "all":
            configs = DATASET_CONFIG.values()
        else:
            configs = [
                DATASET_CONFIG[args.dataset]
            ]

        for config in configs:

            result = ingest_dataset(
                spark,
                config,
                args.input_dir,
                args.output_dir,
            )

            results.append(result)

        print("\n=== INGESTION SUMMARY ===")

        for result in results:
            print(
                f"{result['dataset']:25} | "
                f"Source: {result['source_records']:8,} | "
                f"Bronze: {result['bronze_records']:8,} | "
                f"{result['status']}"
            )

        print(
            f"\nDatasets processed: {len(results)}"
        )

        print(
            "Total records ingested:",
            f"{sum(r['bronze_records'] for r in results):,}",
        )

        print("\nBronze ingestion completed!")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()