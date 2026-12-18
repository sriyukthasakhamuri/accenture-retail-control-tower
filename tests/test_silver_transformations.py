
from datetime import datetime
from decimal import Decimal

import pytest

from pyspark.sql import SparkSession

from src.spark.schemas import SCHEMA_REGISTRY

from src.spark.silver_transformations import (
    TRANSFORMATION_REGISTRY,
    apply_transformations,
)


@pytest.fixture(scope="module")
def spark():

    session = (
        SparkSession.builder
        .appName("SilverTransformationTests")
        .master("local[2]")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


def transform_record(spark, dataset, **values):

    schema = SCHEMA_REGISTRY[dataset]

    record = tuple(
        values.get(field.name)
        for field in schema.fields
    )

    df = spark.createDataFrame(
        [record],
        schema=schema,
    )

    return apply_transformations(
        df,
        dataset,
    ).first()


# ============================================================
# REGISTRY TEST
# ============================================================

def test_transformation_registry():

    assert set(TRANSFORMATION_REGISTRY) == set(
        SCHEMA_REGISTRY
    )

    assert len(TRANSFORMATION_REGISTRY) == 9


# ============================================================
# ORDERS
# ============================================================

def test_valid_order(spark):

    row = transform_record(
        spark,
        "orders",
        order_id="ORD001",
        customer_id="CUS001",
        order_status=" DELIVERED ",
        order_purchase_timestamp="2018-01-01 10:00:00",
    )

    assert row.order_status == "delivered"

    assert isinstance(
        row.order_purchase_timestamp,
        datetime,
    )

    assert row["_business_rejection_reason"] == ""


def test_invalid_order_status(spark):

    row = transform_record(
        spark,
        "orders",
        order_status="unknown",
        order_purchase_timestamp="2018-01-01 10:00:00",
    )

    assert (
        "Invalid order status"
        in row["_business_rejection_reason"]
    )


def test_invalid_order_timestamp(spark):

    row = transform_record(
        spark,
        "orders",
        order_status="delivered",
        order_purchase_timestamp="invalid-date",
    )

    assert row.order_purchase_timestamp is None

    assert (
        "Invalid timestamp"
        in row["_business_rejection_reason"]
    )


# ============================================================
# CUSTOMERS
# ============================================================

def test_customer_normalization(spark):

    row = transform_record(
        spark,
        "customers",
        customer_id="CUS001",
        customer_unique_id="UNIQUE001",
        customer_city=" Sao Paulo ",
        customer_state=" sp ",
        customer_zip_code_prefix="1234",
    )

    assert row.customer_city == "sao paulo"
    assert row.customer_state == "SP"
    assert row.customer_zip_code_prefix == "01234"

    assert row["_business_rejection_reason"] == ""


def test_invalid_customer_state(spark):

    row = transform_record(
        spark,
        "customers",
        customer_state="XX",
        customer_zip_code_prefix="12345",
    )

    assert (
        "Invalid customer state"
        in row["_business_rejection_reason"]
    )


def test_invalid_customer_zip(spark):

    row = transform_record(
        spark,
        "customers",
        customer_state="SP",
        customer_zip_code_prefix="ABCDE",
    )

    assert (
        "Invalid customer ZIP code"
        in row["_business_rejection_reason"]
    )


# ============================================================
# ORDER ITEMS
# ============================================================

def test_valid_order_item(spark):

    row = transform_record(
        spark,
        "order_items",
        order_id="ORD001",
        order_item_id=1,
        product_id="PROD001",
        seller_id="SELL001",
        price=Decimal("99.99"),
        freight_value=Decimal("10.50"),
        shipping_limit_date="2018-01-05 12:00:00",
    )

    assert row.price == Decimal("99.99")

    assert isinstance(
        row.shipping_limit_date,
        datetime,
    )

    assert row["_business_rejection_reason"] == ""


def test_negative_product_price(spark):

    row = transform_record(
        spark,
        "order_items",
        order_item_id=1,
        price=Decimal("-10.00"),
        freight_value=Decimal("5.00"),
    )

    assert (
        "Negative product price"
        in row["_business_rejection_reason"]
    )


def test_invalid_order_item_id(spark):

    row = transform_record(
        spark,
        "order_items",
        order_item_id=0,
        price=Decimal("10.00"),
    )

    assert (
        "Invalid order item ID"
        in row["_business_rejection_reason"]
    )


# ============================================================
# PAYMENTS
# ============================================================

def test_valid_payment(spark):

    row = transform_record(
        spark,
        "payments",
        order_id="ORD001",
        payment_sequential=1,
        payment_type=" CREDIT_CARD ",
        payment_installments=3,
        payment_value=Decimal("150.00"),
    )

    assert row.payment_type == "credit_card"
    assert row.payment_value == Decimal("150.00")

    assert row["_business_rejection_reason"] == ""


def test_invalid_payment_type(spark):

    row = transform_record(
        spark,
        "payments",
        payment_sequential=1,
        payment_type="unknown",
        payment_value=Decimal("100.00"),
    )

    assert (
        "Invalid payment type"
        in row["_business_rejection_reason"]
    )


def test_negative_payment_value(spark):

    row = transform_record(
        spark,
        "payments",
        payment_sequential=1,
        payment_type="credit_card",
        payment_value=Decimal("-100.00"),
    )

    assert (
        "Negative payment value"
        in row["_business_rejection_reason"]
    )


# ============================================================
# PRODUCTS
# ============================================================

def test_valid_product(spark):

    row = transform_record(
        spark,
        "products",
        product_id="PROD001",
        product_category_name=" Electronics ",
        product_name_lenght=39.0,
        product_weight_g=150.0,
    )

    assert row.product_category_name == "electronics"
    assert row.product_name_lenght == 39.0

    assert row["_business_rejection_reason"] == ""


def test_negative_product_weight(spark):

    row = transform_record(
        spark,
        "products",
        product_weight_g=-100.0,
    )

    assert (
        "Invalid numeric value: product_weight_g"
        in row["_business_rejection_reason"]
    )


@pytest.mark.parametrize(
    "invalid_value",
    [float("nan"), float("inf"), float("-inf")],
)
def test_invalid_product_numeric_values(
    spark,
    invalid_value,
):

    row = transform_record(
        spark,
        "products",
        product_weight_g=invalid_value,
    )

    assert (
        "Invalid numeric value: product_weight_g"
        in row["_business_rejection_reason"]
    )


def test_optional_product_fields(spark):

    row = transform_record(
        spark,
        "products",
        product_id="PROD001",
    )

    assert row.product_weight_g is None

    assert row["_business_rejection_reason"] == ""


# ============================================================
# SELLERS
# ============================================================

def test_seller_normalization(spark):

    row = transform_record(
        spark,
        "sellers",
        seller_id="SELL001",
        seller_city=" Curitiba ",
        seller_state=" pr ",
        seller_zip_code_prefix="1234",
    )

    assert row.seller_city == "curitiba"
    assert row.seller_state == "PR"
    assert row.seller_zip_code_prefix == "01234"

    assert row["_business_rejection_reason"] == ""


def test_invalid_seller_state(spark):

    row = transform_record(
        spark,
        "sellers",
        seller_state="ZZ",
    )

    assert (
        "Invalid seller state"
        in row["_business_rejection_reason"]
    )


# ============================================================
# REVIEWS
# ============================================================

def test_valid_review(spark):

    row = transform_record(
        spark,
        "reviews",
        review_id="REV001",
        order_id="ORD001",
        review_score=5,
        review_creation_date="2018-01-01 10:00:00",
    )

    assert row.review_score == 5

    assert isinstance(
        row.review_creation_date,
        datetime,
    )

    assert row["_business_rejection_reason"] == ""


@pytest.mark.parametrize("score", [0, 6, -1])
def test_invalid_review_score(spark, score):

    row = transform_record(
        spark,
        "reviews",
        review_score=score,
    )

    assert (
        "Review score outside valid range"
        in row["_business_rejection_reason"]
    )


# ============================================================
# GEOLOCATION
# ============================================================

def test_valid_geolocation(spark):

    row = transform_record(
        spark,
        "geolocation",
        geolocation_zip_code_prefix="1234",
        geolocation_lat=-23.55,
        geolocation_lng=-46.63,
        geolocation_city=" Sao Paulo ",
        geolocation_state=" sp ",
    )

    assert row.geolocation_zip_code_prefix == "01234"
    assert row.geolocation_city == "sao paulo"
    assert row.geolocation_state == "SP"

    assert row["_business_rejection_reason"] == ""


def test_invalid_latitude(spark):

    row = transform_record(
        spark,
        "geolocation",
        geolocation_lat=100.0,
        geolocation_lng=-46.63,
    )

    assert (
        "Invalid latitude"
        in row["_business_rejection_reason"]
    )


def test_invalid_longitude(spark):

    row = transform_record(
        spark,
        "geolocation",
        geolocation_lat=-23.55,
        geolocation_lng=200.0,
    )

    assert (
        "Invalid longitude"
        in row["_business_rejection_reason"]
    )


# ============================================================
# CATEGORY TRANSLATION
# ============================================================

def test_category_translation(spark):

    row = transform_record(
        spark,
        "category_translation",
        product_category_name=" ESPORTE_LAZER ",
        product_category_name_english=" SPORTS_LEISURE ",
    )

    assert (
        row.product_category_name
        == "esporte_lazer"
    )

    assert (
        row.product_category_name_english
        == "sports_leisure"
    )

    assert row["_business_rejection_reason"] == ""


# ============================================================
# ERROR HANDLING
# ============================================================

def test_unknown_dataset(spark):

    df = spark.createDataFrame(
        [("test",)],
        ["value"],
    )

    with pytest.raises(
        ValueError,
        match="No transformation registered",
    ):

        apply_transformations(
            df,
            "unknown_dataset",
        )


def test_multiple_rejection_reasons(spark):

    row = transform_record(
        spark,
        "payments",
        payment_sequential=0,
        payment_type="invalid",
        payment_installments=-1,
        payment_value=Decimal("-50.00"),
    )

    reasons = row["_business_rejection_reason"]

    assert "Invalid payment sequence" in reasons
    assert "Invalid payment type" in reasons
    assert "Negative payment installments" in reasons
    assert "Negative payment value" in reasons
