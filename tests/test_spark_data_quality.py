
import pytest

from pyspark.sql import SparkSession

from src.spark.clean_orders import (
    clean_orders,
    ORDERS_SCHEMA,
)


@pytest.fixture(scope="session")
def spark():
    session = (
        SparkSession.builder
        .appName("RetailSparkTests")
        .master("local[2]")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


def make_order(
    order_id="ORD001",
    customer_id="CUS001",
    status="delivered",
    purchase="2024-01-01 10:00:00",
    delivery=None,
):
    return (
        order_id,
        customer_id,
        status,
        purchase,
        None,
        None,
        delivery,
        "2024-01-10 10:00:00",
    )


def test_valid_order(spark):
    df = spark.createDataFrame(
        [make_order()],
        ORDERS_SCHEMA
    )

    clean, rejected = clean_orders(df)

    assert clean.count() == 1
    assert rejected.count() == 0


def test_missing_order_id(spark):
    df = spark.createDataFrame(
        [make_order(order_id=None)],
        ORDERS_SCHEMA
    )

    clean, rejected = clean_orders(df)

    assert clean.count() == 0
    assert rejected.count() == 1
    assert "Missing order ID" in (
        rejected.first().rejection_reason
    )


def test_missing_customer_id(spark):
    df = spark.createDataFrame(
        [make_order(customer_id=None)],
        ORDERS_SCHEMA
    )

    clean, rejected = clean_orders(df)

    assert clean.count() == 0
    assert rejected.count() == 1


def test_duplicate_order_ids(spark):
    df = spark.createDataFrame(
        [make_order(), make_order()],
        ORDERS_SCHEMA
    )

    clean, rejected = clean_orders(df)

    assert clean.count() == 0
    assert rejected.count() == 2


def test_invalid_timestamp(spark):
    df = spark.createDataFrame(
        [make_order(purchase="invalid-date")],
        ORDERS_SCHEMA
    )

    clean, rejected = clean_orders(df)

    assert clean.count() == 0
    assert rejected.count() == 1


def test_optional_delivery_date(spark):
    df = spark.createDataFrame(
        [
            make_order(
                status="cancelled",
                delivery=None
            )
        ],
        ORDERS_SCHEMA
    )

    clean, rejected = clean_orders(df)

    assert clean.count() == 1
    assert rejected.count() == 0


def test_status_normalization(spark):
    df = spark.createDataFrame(
        [make_order(status="DELIVERED")],
        ORDERS_SCHEMA
    )

    clean, _ = clean_orders(df)

    assert clean.first().order_status == "delivered"


def test_whitespace_removal(spark):
    df = spark.createDataFrame(
        [
            make_order(
                order_id=" ORD001 ",
                customer_id=" CUS001 ",
                status=" delivered "
            )
        ],
        ORDERS_SCHEMA
    )

    clean, _ = clean_orders(df)

    row = clean.first()

    assert row.order_id == "ORD001"
    assert row.customer_id == "CUS001"
    assert row.order_status == "delivered"


def test_record_reconciliation(spark):
    df = spark.createDataFrame(
        [
            make_order(order_id="ORD001"),
            make_order(order_id="ORD002"),
            make_order(order_id=None),
            make_order(order_id="ORD003"),
            make_order(order_id="ORD003"),
        ],
        ORDERS_SCHEMA
    )

    clean, rejected = clean_orders(df)

    assert clean.count() == 2
    assert rejected.count() == 3

    assert df.count() == (
        clean.count() + rejected.count()
    )
