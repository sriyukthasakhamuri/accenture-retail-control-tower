import pytest

from pyspark.sql import SparkSession
from pyspark.sql.types import (
    StructType,
    StructField,
    StringType,
    IntegerType,
)

from src.spark.dataset_config import DatasetConfig

from src.spark.data_quality_engine import (
    validate_dataset,
    calculate_quality_metrics,
)


@pytest.fixture(scope="module")
def spark():

    session = (
        SparkSession.builder
        .appName("SilverDataQualityTests")
        .master("local[2]")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


CUSTOMER_SCHEMA = StructType([
    StructField("customer_id", StringType(), True),
    StructField("customer_unique_id", StringType(), True),
    StructField("customer_city", StringType(), True),
])


CUSTOMER_CONFIG = DatasetConfig(
    name="customers",
    filename="customers.csv",
    schema=CUSTOMER_SCHEMA,
    primary_keys=("customer_id",),
    required_columns=(
        "customer_id",
        "customer_unique_id",
    ),
)


ITEM_SCHEMA = StructType([
    StructField("order_id", StringType(), True),
    StructField("order_item_id", IntegerType(), True),
    StructField("product_id", StringType(), True),
])


ITEM_CONFIG = DatasetConfig(
    name="order_items",
    filename="order_items.csv",
    schema=ITEM_SCHEMA,
    primary_keys=(
        "order_id",
        "order_item_id",
    ),
    required_columns=(
        "order_id",
        "order_item_id",
        "product_id",
    ),
)


def test_valid_records(spark):

    df = spark.createDataFrame(
        [
            ("C001", "U001", "Charlotte"),
            ("C002", "U002", "New York"),
        ],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        CUSTOMER_CONFIG,
    )

    assert clean.count() == 2
    assert rejected.count() == 0


def test_missing_required_field(spark):

    df = spark.createDataFrame(
        [
            ("C001", None, "Charlotte"),
        ],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        CUSTOMER_CONFIG,
    )

    assert clean.count() == 0
    assert rejected.count() == 1

    reason = rejected.first().rejection_reason

    assert (
        "Missing required field: customer_unique_id"
        in reason
    )


def test_empty_required_field(spark):

    df = spark.createDataFrame(
        [
            ("C001", "   ", "Charlotte"),
        ],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        CUSTOMER_CONFIG,
    )

    assert clean.count() == 0
    assert rejected.count() == 1


def test_duplicate_primary_keys(spark):

    df = spark.createDataFrame(
        [
            ("C001", "U001", "Charlotte"),
            ("C001", "U002", "New York"),
            ("C002", "U003", "Boston"),
        ],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        CUSTOMER_CONFIG,
    )

    assert clean.count() == 1
    assert rejected.count() == 2

    for row in rejected.collect():

        assert (
            "Duplicate primary key"
            in row.rejection_reason
        )


def test_composite_primary_keys(spark):

    df = spark.createDataFrame(
        [
            ("O001", 1, "P001"),
            ("O001", 2, "P002"),
            ("O002", 1, "P003"),
            ("O002", 1, "P004"),
        ],
        ITEM_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        ITEM_CONFIG,
    )

    assert clean.count() == 2
    assert rejected.count() == 2


def test_missing_composite_key(spark):

    df = spark.createDataFrame(
        [
            ("O001", None, "P001"),
        ],
        ITEM_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        ITEM_CONFIG,
    )

    assert clean.count() == 0
    assert rejected.count() == 1

    assert (
        "Missing primary key"
        in rejected.first().rejection_reason
    )


def test_whitespace_normalization(spark):

    df = spark.createDataFrame(
        [
            (" C001 ", " U001 ", " Charlotte "),
        ],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        CUSTOMER_CONFIG,
    )

    assert rejected.count() == 0

    row = clean.first()

    assert row.customer_id == "C001"
    assert row.customer_unique_id == "U001"
    assert row.customer_city == "Charlotte"


def test_dataset_without_primary_keys(spark):

    config = DatasetConfig(
        name="customers_without_keys",
        filename="customers.csv",
        schema=CUSTOMER_SCHEMA,
        primary_keys=(),
        required_columns=("customer_id",),
    )

    df = spark.createDataFrame(
        [
            ("C001", "U001", "Charlotte"),
            ("C001", "U001", "Charlotte"),
        ],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        config,
    )

    assert clean.count() == 2
    assert rejected.count() == 0


def test_missing_schema_columns(spark):

    df = spark.createDataFrame(
        [("C001",)],
        ["customer_id"],
    )

    with pytest.raises(
        ValueError,
        match="Missing columns",
    ):

        validate_dataset(
            df,
            CUSTOMER_CONFIG,
        )


def test_record_reconciliation(spark):

    df = spark.createDataFrame(
        [
            ("C001", "U001", "Charlotte"),
            ("C002", "U002", "Boston"),
            ("C003", None, "Chicago"),
            ("C004", "U004", "Dallas"),
        ],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        CUSTOMER_CONFIG,
    )

    metrics = calculate_quality_metrics(
        df,
        clean,
        rejected,
        "customers",
    )

    assert metrics["source_records"] == 4
    assert metrics["valid_records"] == 3
    assert metrics["rejected_records"] == 1
    assert metrics["quality_rate"] == 75.0
    assert metrics["reconciled"] is True


def test_empty_dataset(spark):

    df = spark.createDataFrame(
        [],
        CUSTOMER_SCHEMA,
    )

    clean, rejected = validate_dataset(
        df,
        CUSTOMER_CONFIG,
    )

    metrics = calculate_quality_metrics(
        df,
        clean,
        rejected,
        "customers",
    )

    assert metrics["source_records"] == 0
    assert metrics["valid_records"] == 0
    assert metrics["rejected_records"] == 0
    assert metrics["quality_rate"] == 0.0
    assert metrics["reconciled"] is True