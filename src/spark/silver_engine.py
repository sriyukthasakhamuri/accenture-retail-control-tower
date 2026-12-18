
import argparse
import json
import logging

from datetime import datetime, timezone
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from src.spark.dataset_config import (
    DATASET_CONFIG,
    DatasetConfig,
)

from src.spark.ingestion_engine import (
    create_spark_session,
)

from src.spark.data_quality_engine import (
    normalize_strings,
    validate_dataset,
    calculate_quality_metrics,
)

from src.spark.silver_transformations import (
    apply_transformations,
)


# ============================================================
# LOGGING AND PATH CONFIGURATION
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_BRONZE = (
    PROJECT_ROOT
    / "data"
    / "spark_output"
    / "bronze"
)

DEFAULT_SILVER = (
    PROJECT_ROOT
    / "data"
    / "spark_output"
    / "silver"
)

DEFAULT_QUARANTINE = (
    PROJECT_ROOT
    / "data"
    / "spark_output"
    / "quarantine"
)

DEFAULT_REPORT = (
    PROJECT_ROOT
    / "data"
    / "spark_output"
    / "reports"
    / "silver_quality_report.json"
)


# ============================================================
# PROCESS INDIVIDUAL DATASET
# ============================================================

def process_dataset(
    spark: SparkSession,
    config: DatasetConfig,
    bronze_dir: Path,
    silver_dir: Path,
    quarantine_dir: Path,
) -> dict:

    source_path = bronze_dir / config.name

    if not source_path.is_dir():

        raise FileNotFoundError(
            f"Bronze dataset not found: {source_path}"
        )

    logger.info(
        "Processing Silver dataset: %s",
        config.name,
    )

    # Read Bronze Parquet
    source = (
        spark.read
        .parquet(str(source_path))
        .cache()
    )

    clean = None
    rejected = None

    try:

        # Normalize business string fields
        normalized = normalize_strings(source)

        # Apply dataset-specific transformations
        transformed = apply_transformations(
            normalized,
            config.name,
        )

        # Apply generic and business validation
        clean, rejected = validate_dataset(
            transformed,
            config,
        )

        # Add Silver processing metadata
        processed_at = datetime.now(timezone.utc)

        clean = (
            clean.withColumn(
                "_silver_processed_at",
                F.lit(processed_at),
            )
            .cache()
        )

        rejected = (
            rejected.withColumn(
                "_silver_processed_at",
                F.lit(processed_at),
            )
            .cache()
        )

        # Calculate and reconcile quality metrics
        metrics = calculate_quality_metrics(
            source,
            clean,
            rejected,
            config.name,
        )

        # Define output locations
        silver_path = silver_dir / config.name

        quarantine_path = (
            quarantine_dir / config.name
        )

        # Write validated records
        (
            clean.write
            .mode("overwrite")
            .parquet(str(silver_path))
        )

        # Write rejected records
        (
            rejected.write
            .mode("overwrite")
            .parquet(str(quarantine_path))
        )

        # Verify persisted record counts
        silver_count = (
            spark.read
            .parquet(str(silver_path))
            .count()
        )

        quarantine_count = (
            spark.read
            .parquet(str(quarantine_path))
            .count()
        )

        if (
            silver_count != metrics["valid_records"]
            or quarantine_count
            != metrics["rejected_records"]
        ):

            raise ValueError(
                f"Persisted record reconciliation failed: "
                f"{config.name}"
            )

        metrics["silver_records"] = silver_count

        metrics["quarantine_records"] = (
            quarantine_count
        )

        metrics["status"] = "SUCCESS"

        logger.info(
            "%s | Source: %s | Valid: %s | "
            "Rejected: %s | Quality: %.2f%%",
            config.name,
            metrics["source_records"],
            metrics["valid_records"],
            metrics["rejected_records"],
            metrics["quality_rate"],
        )

        return metrics

    finally:

        source.unpersist()

        if clean is not None:
            clean.unpersist()

        if rejected is not None:
            rejected.unpersist()


# ============================================================
# GENERATE QUALITY REPORT
# ============================================================

def save_quality_report(
    results: list[dict],
    report_path: Path,
) -> dict:

    total_source = sum(
        result["source_records"]
        for result in results
    )

    total_valid = sum(
        result["valid_records"]
        for result in results
    )

    total_rejected = sum(
        result["rejected_records"]
        for result in results
    )

    overall_quality_rate = (
        round(
            total_valid / total_source * 100,
            2,
        )
        if total_source > 0
        else 0.0
    )

    report = {
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "pipeline": "bronze_to_silver",

        "datasets_processed": len(results),

        "total_source_records": total_source,

        "total_valid_records": total_valid,

        "total_rejected_records": total_rejected,

        "overall_quality_rate": (
            overall_quality_rate
        ),

        "reconciled": (
            total_source
            == total_valid + total_rejected
        ),

        "datasets": results,
    }

    report_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with report_path.open(
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(
            report,
            file,
            indent=4,
        )

    logger.info(
        "Quality report saved: %s",
        report_path,
    )

    return report


# ============================================================
# PRINT PROCESSING SUMMARY
# ============================================================

def print_summary(
    results: list[dict],
    report: dict,
) -> None:

    print("\n=== SILVER PROCESSING SUMMARY ===\n")

    print(
        f"{'Dataset':25} | "
        f"{'Source':>10} | "
        f"{'Valid':>10} | "
        f"{'Rejected':>10} | "
        f"{'Quality':>9}"
    )

    print("-" * 80)

    for result in results:

        print(
            f"{result['dataset']:25} | "
            f"{result['source_records']:10,} | "
            f"{result['valid_records']:10,} | "
            f"{result['rejected_records']:10,} | "
            f"{result['quality_rate']:8.2f}%"
        )

    print("-" * 80)

    print(
        "\nDatasets processed:",
        report["datasets_processed"],
    )

    print(
        "Total source records:",
        f"{report['total_source_records']:,}",
    )

    print(
        "Total valid records:",
        f"{report['total_valid_records']:,}",
    )

    print(
        "Total rejected records:",
        f"{report['total_rejected_records']:,}",
    )

    print(
        "Overall quality rate:",
        f"{report['overall_quality_rate']:.2f}%",
    )

    print(
        "Record reconciliation:",
        "PASS" if report["reconciled"] else "FAIL",
    )

    print("\nSilver processing completed!")


# ============================================================
# COMMAND LINE INTERFACE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="Retail Silver Processing Engine"
    )

    parser.add_argument(
        "--bronze-dir",
        type=Path,
        default=DEFAULT_BRONZE,
    )

    parser.add_argument(
        "--silver-dir",
        type=Path,
        default=DEFAULT_SILVER,
    )

    parser.add_argument(
        "--quarantine-dir",
        type=Path,
        default=DEFAULT_QUARANTINE,
    )

    parser.add_argument(
        "--report-path",
        type=Path,
        default=DEFAULT_REPORT,
    )

    parser.add_argument(
        "--dataset",
        choices=["all", *DATASET_CONFIG.keys()],
        default="all",
    )

    args = parser.parse_args()

    # Prevent accidental overwriting of input data
    paths = [
        args.bronze_dir.resolve(),
        args.silver_dir.resolve(),
        args.quarantine_dir.resolve(),
    ]

    for index, path in enumerate(paths):

        for other in paths[index + 1:]:

            if (
                path == other
                or path in other.parents
                or other in path.parents
            ):

                parser.error(
                    "Bronze, Silver and quarantine "
                    "directories must not overlap."
                )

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

            result = process_dataset(
                spark,
                config,
                args.bronze_dir,
                args.silver_dir,
                args.quarantine_dir,
            )

            results.append(result)

        report = save_quality_report(
            results,
            args.report_path,
        )

        print_summary(
            results,
            report,
        )

    finally:

        spark.stop()


if __name__ == "__main__":
    main()
