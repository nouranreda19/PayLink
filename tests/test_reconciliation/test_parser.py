from decimal import Decimal

import pytest

from app.modules.reconciliation.parser import parse_settlement_csv


def test_parse_valid_csv():
    content = (
        "payment_reference,amount,status\n"
        "PAY-001,100.00,Completed\n"
        "PAY-002,250.50,Completed\n"
    )

    records = parse_settlement_csv(content)

    assert len(records) == 2

    assert records[0].payment_reference == "PAY-001"
    assert records[0].amount == Decimal("100.00")
    assert records[0].status == "Completed"

    assert records[1].payment_reference == "PAY-002"
    assert records[1].amount == Decimal("250.50")


def test_parse_empty_report():
    content = "payment_reference,amount,status\n"

    records = parse_settlement_csv(content)

    assert records == []


def test_missing_required_column():
    content = (
        "payment_reference,amount\n"
        "PAY-001,100.00\n"
    )

    with pytest.raises(ValueError):
        parse_settlement_csv(content)


def test_invalid_amount():
    content = (
        "payment_reference,amount,status\n"
        "PAY-001,invalid,Completed\n"
    )

    with pytest.raises(ValueError):
        parse_settlement_csv(content)


def test_missing_payment_reference():
    content = (
        "payment_reference,amount,status\n"
        ",100.00,Completed\n"
    )

    with pytest.raises(ValueError):
        parse_settlement_csv(content)


def test_missing_status():
    content = (
        "payment_reference,amount,status\n"
        "PAY-001,100.00,\n"
    )

    with pytest.raises(ValueError):
        parse_settlement_csv(content)


def test_strip_whitespace():
    content = (
        "payment_reference,amount,status\n"
        " PAY-001 , 100.00 , Completed \n"
    )

    records = parse_settlement_csv(content)

    assert records[0].payment_reference == "PAY-001"
    assert records[0].amount == Decimal("100.00")
    assert records[0].status == "Completed"

@pytest.mark.parametrize(
    "amount",
    ["-100.00", "0.00", "NaN", "Infinity", "-Infinity", ""],
)
def test_invalid_payment_amounts(amount):
    content = (
        "payment_reference,amount,status\n"
        f"PAY-001,{amount},Completed\n"
    )

    with pytest.raises(ValueError):
        parse_settlement_csv(content)


def test_empty_csv_content():
    with pytest.raises(ValueError):
        parse_settlement_csv("")


def test_incomplete_row():
    content = (
        "payment_reference,amount,status\n"
        "PAY-001,100.00\n"
    )

    with pytest.raises(ValueError):
        parse_settlement_csv(content)


def test_extra_column():
    content = (
        "payment_reference,amount,status,description\n"
        "PAY-001,100.00,Completed,Electricity bill\n"
    )

    records = parse_settlement_csv(content)

    assert len(records) == 1
    assert records[0].payment_reference == "PAY-001"
    assert records[0].amount == Decimal("100.00")


def test_preserve_decimal_precision():
    content = (
        "payment_reference,amount,status\n"
        "PAY-001,1234.56,Completed\n"
    )

    records = parse_settlement_csv(content)

    assert records[0].amount == Decimal("1234.56")