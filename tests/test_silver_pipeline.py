
import json
from datetime import datetime, timezone

import pytest

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import TimestampType

from src.spark.dataset_config import DATASET_CONFIG
from src.spark.schemas import ORDERS_SCHEMA

from src.spark.silver_engine import (
    process_dataset,
    save_quality_report,
)


@pytest.fixture(scope="module")
def spark():

    session = (
        SparkSession.builder
        .appName("SilverPipelineIntegrationTests")
        .master("local[2]")
        .config("spark.sql.shuffle.partitions", "4")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


def make_order(**overrides):

    record = {
        "order_id": "ORD001",
        "customer_id": "CUS001",
        "order_status": "delivered",
        "order_purchase_timestamp": "2018-01-01 10:00:00",
        "order_approved_at": "2018-01-01 11:00:00",
        "order_delivered_carrier_date": "2018-01-02 10:00:00",
        "order_delivered_customer_date": "2018-01-05 10:00:00",
        "order_estimated_delivery_date": "2018-01-10 10:00:00",
    }

    record.update(overrides)

    return record


@pytest.fixture(scope="module")
def pipeline(spark, tmp_path_factory):

    root = tmp_path_factory.mktemp("silver_pipeline")

    bronze_dir = root / "bronze"
    silver_dir = root / "silver"
    quarantine_dir = root / "quarantine"
    report_path = root / "reports" / "quality.json"

    records = [
        make_order(order_id="ORD001"),

        make_order(
            order_id="ORD002",
            customer_id=" CUS002 ",
            order_status=" DELIVERED ",
        ),

        make_order(order_id=None),

        make_order(
            order_id="ORD003",
            order_purchase_timestamp="invalid-date",
        ),

        make_order(order_id="ORD004"),

        make_order(order_id="ORD004"),
    ]

    ingested_at = datetime.now(timezone.utc)

    bronze = (
        spark.createDataFrame(
            records,
            schema=ORDERS_SCHEMA,
        )
        .withColumn(
            "_ingested_at",
            F.lit(ingested_at),
        )
        .withColumn(
            "_source_file",
            F.lit("olist_orders_dataset.csv"),
        )
        .withColumn(
            "_dataset_name",
            F.lit("orders"),
        )
    )

    bronze.write.mode("overwrite").parquet(
        str(bronze_dir / "orders")
    )

    metrics = process_dataset(
        spark,
        DATASET_CONFIG["orders"],
        bronze_dir,
        silver_dir,
        quarantine_dir,
    )

    report = save_quality_report(
        [metrics],
        report_path,
    )

    return {
        "bronze_dir": bronze_dir,
        "silver_dir": silver_dir,
        "quarantine_dir": quarantine_dir,
        "report_path": report_path,
        "metrics": metrics,
        "report": report,
    }


# ============================================================
# 1. RECORD RECONCILIATION
# ============================================================

def test_record_reconciliation(pipeline):

    metrics = pipeline["metrics"]

    assert metrics["source_records"] == 6
    assert metrics["valid_records"] == 2
    assert metrics["rejected_records"] == 4

    assert metrics["source_records"] == (
        metrics["valid_records"]
        + metrics["rejected_records"]
    )

    assert metrics["reconciled"] is True
    assert metrics["status"] == "SUCCESS"


# ============================================================
# 2. SILVER OUTPUT
# ============================================================

def test_silver_output(spark, pipeline):

    silver = spark.read.parquet(
        str(pipeline["silver_dir"] / "orders")
    )

    assert silver.count() == 2

    order_ids = {
        row.order_id
        for row in silver.select("order_id").collect()
    }

    assert order_ids == {"ORD001", "ORD002"}


# ============================================================
# 3. QUARANTINE OUTPUT
# ============================================================

def test_quarantine_output(spark, pipeline):

    rejected = spark.read.parquet(
        str(pipeline["quarantine_dir"] / "orders")
    )

    assert rejected.count() == 4

    assert rejected.filter(
        F.col("order_id").isNull()
    ).count() == 1

    assert rejected.filter(
        F.col("order_id") == "ORD003"
    ).count() == 1

    assert rejected.filter(
        F.col("order_id") == "ORD004"
    ).count() == 2


# ============================================================
# 4. REJECTION REASONS
# ============================================================

def test_rejection_reasons(spark, pipeline):

    rejected = spark.read.parquet(
        str(pipeline["quarantine_dir"] / "orders")
    )

    assert "rejection_reason" in rejected.columns

    assert rejected.filter(
        F.col("rejection_reason").isNull()
        | (F.trim(F.col("rejection_reason")) == "")
    ).count() == 0

    duplicates = rejected.filter(
        F.col("order_id") == "ORD004"
    )

    for row in duplicates.collect():

        assert "Duplicate primary key" in row.rejection_reason


# ============================================================
# 5. METADATA PRESERVATION
# ============================================================

def test_metadata_preservation(spark, pipeline):

    expected_metadata = {
        "_ingested_at",
        "_source_file",
        "_dataset_name",
        "_silver_processed_at",
    }

    for directory in [
        pipeline["silver_dir"],
        pipeline["quarantine_dir"],
    ]:

        df = spark.read.parquet(
            str(directory / "orders")
        )

        assert expected_metadata.issubset(
            set(df.columns)
        )

        assert df.filter(
            F.col("_ingested_at").isNull()
            | F.col("_silver_processed_at").isNull()
            | F.col("_source_file").isNull()
            | F.col("_dataset_name").isNull()
        ).count() == 0

        assert df.filter(
            (F.col("_dataset_name") != "orders")
            | (
                F.col("_source_file")
                != "olist_orders_dataset.csv"
            )
        ).count() == 0


# ============================================================
# 6. TIMESTAMP TRANSFORMATION
# ============================================================

def test_timestamp_transformation(spark, pipeline):

    silver = spark.read.parquet(
        str(pipeline["silver_dir"] / "orders")
    )

    timestamp_columns = [
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ]

    for column in timestamp_columns:

        assert isinstance(
            silver.schema[column].dataType,
            TimestampType,
        )


# ============================================================
# 7. STRING NORMALIZATION
# ============================================================

def test_string_normalization(spark, pipeline):

    silver = spark.read.parquet(
        str(pipeline["silver_dir"] / "orders")
    )

    row = silver.filter(
        F.col("order_id") == "ORD002"
    ).first()

    assert row.customer_id == "CUS002"
    assert row.order_status == "delivered"


# ============================================================
# 8. QUALITY METRICS
# ============================================================

def test_quality_metrics(pipeline):

    metrics = pipeline["metrics"]

    assert metrics["quality_rate"] == 33.33
    assert metrics["silver_records"] == 2
    assert metrics["quarantine_records"] == 4


# ============================================================
# 9. JSON QUALITY REPORT
# ============================================================

def test_quality_report(pipeline):

    report_path = pipeline["report_path"]

    assert report_path.is_file()

    with report_path.open(
        "r",
        encoding="utf-8",
    ) as file:

        report = json.load(file)

    assert report == pipeline["report"]
    assert report["pipeline"] == "bronze_to_silver"
    assert report["datasets_processed"] == 1
    assert report["total_source_records"] == 6
    assert report["total_valid_records"] == 2
    assert report["total_rejected_records"] == 4
    assert report["overall_quality_rate"] == 33.33
    assert report["reconciled"] is True
    assert report["datasets"] == [pipeline["metrics"]]


# ============================================================
# 10. REPEATABLE EXECUTION
# ============================================================

def test_repeatable_execution(spark, pipeline):

    second_run = process_dataset(
        spark,
        DATASET_CONFIG["orders"],
        pipeline["bronze_dir"],
        pipeline["silver_dir"],
        pipeline["quarantine_dir"],
    )

    assert second_run == pipeline["metrics"]

    silver = spark.read.parquet(
        str(pipeline["silver_dir"] / "orders")
    )

    rejected = spark.read.parquet(
        str(pipeline["quarantine_dir"] / "orders")
    )

    assert silver.count() == 2
    assert rejected.count() == 4

    assert silver.select(
        "order_id"
    ).distinct().count() == 2


# ============================================================
# 11. MISSING BRONZE DATASET
# ============================================================

def test_missing_bronze_dataset(spark, tmp_path):

    with pytest.raises(
        FileNotFoundError,
        match="Bronze dataset not found",
    ):

        process_dataset(
            spark,
            DATASET_CONFIG["orders"],
            tmp_path / "bronze",
            tmp_path / "silver",
            tmp_path / "quarantine",
        )
