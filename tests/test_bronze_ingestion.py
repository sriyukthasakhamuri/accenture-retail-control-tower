import csv
from pathlib import Path

import pytest

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import TimestampType

from src.spark.schemas import SCHEMA_REGISTRY

from src.spark.dataset_config import DATASET_CONFIG

from src.spark.ingestion_engine import (
    load_dataset,
    add_ingestion_metadata,
    ingest_dataset,
)


# ============================================================
# TEST CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

FIXTURE_DIR = PROJECT_ROOT / "tests" / "fixtures" / "raw"

EXPECTED_DATASETS = {
    "orders",
    "customers",
    "order_items",
    "payments",
    "products",
    "sellers",
    "reviews",
    "geolocation",
    "category_translation",
}

METADATA_COLUMNS = {
    "_ingested_at",
    "_source_file",
    "_dataset_name",
}


# ============================================================
# SPARK TEST FIXTURE
# ============================================================

@pytest.fixture(scope="module")
def spark():

    session = (
        SparkSession.builder
        .appName("RetailBronzeIngestionTests")
        .master("local[2]")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


# ============================================================
# HELPER FUNCTION
# ============================================================

def count_csv_records(path):

    with path.open(
        encoding="utf-8-sig",
        newline="",
    ) as file:

        reader = csv.reader(file)

        next(reader, None)

        return sum(
            1 for row in reader if row
        )


# ============================================================
# TEST 1: SCHEMA REGISTRY
# ============================================================

def test_schema_registry():

    assert len(SCHEMA_REGISTRY) == 9

    assert set(SCHEMA_REGISTRY) == EXPECTED_DATASETS

    for name, schema in SCHEMA_REGISTRY.items():

        assert len(schema.fields) > 0, (
            f"Empty schema: {name}"
        )

        assert len(schema.fieldNames()) == len(
            set(schema.fieldNames())
        ), f"Duplicate columns: {name}"


# ============================================================
# TEST 2: DATASET CONFIGURATION
# ============================================================

def test_dataset_configuration():

    assert set(DATASET_CONFIG) == EXPECTED_DATASETS

    for name, config in DATASET_CONFIG.items():

        assert config.name == name

        assert config.schema == SCHEMA_REGISTRY[name]

        schema_columns = set(
            config.schema.fieldNames()
        )

        assert set(config.primary_keys).issubset(
            schema_columns
        )

        assert set(config.required_columns).issubset(
            schema_columns
        )

        assert config.filename.endswith(".csv")


# ============================================================
# TEST 3: SOURCE FIXTURE FILES
# ============================================================

def test_source_fixture_files():

    assert FIXTURE_DIR.is_dir()

    for config in DATASET_CONFIG.values():

        source_path = FIXTURE_DIR / config.filename

        assert source_path.is_file(), (
            f"Missing fixture: {config.filename}"
        )

        assert source_path.stat().st_size > 0

        with source_path.open(
            encoding="utf-8-sig",
            newline="",
        ) as file:

            header = next(csv.reader(file))

        assert header == config.schema.fieldNames()


# ============================================================
# TEST 4: CSV LOADING
# ============================================================

def test_load_dataset(spark):

    config = DATASET_CONFIG["orders"]

    df = load_dataset(
        spark,
        config,
        FIXTURE_DIR,
    )

    expected_count = count_csv_records(
        FIXTURE_DIR / config.filename
    )

    assert df.count() > 0

    assert df.count() == expected_count

    assert df.schema == config.schema

    assert df.columns == config.schema.fieldNames()


# ============================================================
# TEST 5: INGESTION METADATA
# ============================================================

def test_ingestion_metadata(spark):

    config = DATASET_CONFIG["orders"]

    df = load_dataset(
        spark,
        config,
        FIXTURE_DIR,
    )

    bronze_df = add_ingestion_metadata(
        df,
        config,
    )

    assert METADATA_COLUMNS.issubset(
        set(bronze_df.columns)
    )

    assert bronze_df.count() == df.count()

    assert isinstance(
        bronze_df.schema["_ingested_at"].dataType,
        TimestampType,
    )

    assert bronze_df.filter(
        F.col("_ingested_at").isNull()
    ).count() == 0

    assert bronze_df.filter(
        F.col("_source_file").isNull()
        | (F.col("_source_file") != config.filename)
    ).count() == 0

    assert bronze_df.filter(
        F.col("_dataset_name").isNull()
        | (F.col("_dataset_name") != config.name)
    ).count() == 0


# ============================================================
# TEST 6: ALL DATASETS BRONZE INGESTION
# ============================================================

@pytest.mark.parametrize(
    "dataset_name",
    sorted(EXPECTED_DATASETS),
)
def test_bronze_ingestion(
    spark,
    tmp_path,
    dataset_name,
):

    config = DATASET_CONFIG[dataset_name]

    output_dir = tmp_path / "bronze"

    expected_count = count_csv_records(
        FIXTURE_DIR / config.filename
    )

    result = ingest_dataset(
        spark,
        config,
        FIXTURE_DIR,
        output_dir,
    )

    assert result["dataset"] == dataset_name

    assert result["status"] == "SUCCESS"

    assert result["source_records"] > 0

    assert result["source_records"] == expected_count

    assert (
        result["source_records"]
        == result["bronze_records"]
    )

    target_path = output_dir / dataset_name

    assert target_path.is_dir()

    assert list(target_path.glob("*.parquet"))

    bronze_df = spark.read.parquet(
        str(target_path)
    )

    assert bronze_df.count() == expected_count

    assert set(bronze_df.columns) == (
        set(config.schema.fieldNames())
        | METADATA_COLUMNS
    )

    for field in config.schema.fields:

        assert (
            bronze_df.schema[field.name].dataType
            == field.dataType
        )

    assert bronze_df.filter(
        F.col("_ingested_at").isNull()
        | F.col("_source_file").isNull()
        | F.col("_dataset_name").isNull()
        | (F.col("_source_file") != config.filename)
        | (F.col("_dataset_name") != dataset_name)
    ).count() == 0


# ============================================================
# TEST 7: MISSING SOURCE FILE
# ============================================================

def test_missing_source_file(
    spark,
    tmp_path,
):

    config = DATASET_CONFIG["orders"]

    with pytest.raises(
        FileNotFoundError,
        match="Source file not found",
    ):

        load_dataset(
            spark,
            config,
            tmp_path,
        )


# ============================================================
# TEST 8: EMPTY DATASET
# ============================================================

def test_empty_dataset(
    spark,
    tmp_path,
):

    config = DATASET_CONFIG["orders"]

    input_dir = tmp_path / "raw"

    output_dir = tmp_path / "bronze"

    input_dir.mkdir()

    source_path = input_dir / config.filename

    with source_path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:

        writer = csv.writer(file)

        writer.writerow(
            config.schema.fieldNames()
        )

    with pytest.raises(
        ValueError,
        match="Empty dataset",
    ):

        ingest_dataset(
            spark,
            config,
            input_dir,
            output_dir,
        )

    assert not (
        output_dir / config.name
    ).exists()