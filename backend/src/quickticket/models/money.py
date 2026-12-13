"""Currency and money value types with JSONB serialization."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from babel.numbers import format_currency, get_currency_precision
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Dialect

from quickticket.models.types import JSONBSerializer

__all__ = (
    "Currency",
    "Money",
    "MoneySerializer",
)

DISPLAY_LOCALE = "en_CA"
"""The locale money is formatted for, until users carry their own."""


class Currency(StrEnum):
    """An enumeration of supported Stripe currencies.

    https://docs.stripe.com/currencies#presentment-currencies
    Last updated: 2026-10-01

    """

    USD = "USD"
    AED = "AED"
    AFN = "AFN"  # not supported by American Express
    ALL = "ALL"
    AMD = "AMD"
    ANG = "ANG"
    AOA = "AOA"  # not supported by American Express
    ARS = "ARS"  # not supported by American Express
    AUD = "AUD"
    AWG = "AWG"
    AZN = "AZN"
    BAM = "BAM"
    BBD = "BBD"
    BDT = "BDT"
    BIF = "BIF"
    BMD = "BMD"
    BND = "BND"
    BOB = "BOB"  # not supported by American Express
    BRL = "BRL"  # not supported by American Express
    BSD = "BSD"
    BWP = "BWP"
    BYN = "BYN"
    BZD = "BZD"
    CAD = "CAD"
    CDF = "CDF"
    CHF = "CHF"
    CLP = "CLP"  # not supported by American Express
    CNY = "CNY"
    COP = "COP"  # not supported by American Express
    CRC = "CRC"  # not supported by American Express
    CVE = "CVE"  # not supported by American Express
    CZK = "CZK"
    DJF = "DJF"  # not supported by American Express
    DKK = "DKK"
    DOP = "DOP"
    DZD = "DZD"
    EGP = "EGP"
    ETB = "ETB"
    EUR = "EUR"
    FJD = "FJD"
    FKP = "FKP"  # not supported by American Express
    GBP = "GBP"
    GEL = "GEL"
    GIP = "GIP"
    GMD = "GMD"
    GNF = "GNF"  # not supported by American Express
    GTQ = "GTQ"  # not supported by American Express
    GYD = "GYD"
    HKD = "HKD"
    HNL = "HNL"  # not supported by American Express
    HTG = "HTG"
    HUF = "HUF"
    IDR = "IDR"
    ILS = "ILS"
    INR = "INR"
    ISK = "ISK"
    JMD = "JMD"
    JPY = "JPY"
    KES = "KES"
    KGS = "KGS"
    KHR = "KHR"
    KMF = "KMF"
    KRW = "KRW"
    KYD = "KYD"
    KZT = "KZT"
    LAK = "LAK"  # not supported by American Express
    LBP = "LBP"
    LKR = "LKR"
    LRD = "LRD"
    LSL = "LSL"
    MAD = "MAD"
    MDL = "MDL"
    MGA = "MGA"
    MKD = "MKD"
    MMK = "MMK"
    MNT = "MNT"
    MOP = "MOP"
    MUR = "MUR"  # not supported by American Express
    MVR = "MVR"
    MWK = "MWK"
    MXN = "MXN"
    MYR = "MYR"
    MZN = "MZN"
    NAD = "NAD"
    NGN = "NGN"
    NIO = "NIO"  # not supported by American Express
    NOK = "NOK"
    NPR = "NPR"
    NZD = "NZD"
    PAB = "PAB"  # not supported by American Express
    PEN = "PEN"  # not supported by American Express
    PGK = "PGK"
    PHP = "PHP"
    PKR = "PKR"
    PLN = "PLN"
    PYG = "PYG"  # not supported by American Express
    QAR = "QAR"
    RON = "RON"
    RSD = "RSD"
    RUB = "RUB"
    RWF = "RWF"
    SAR = "SAR"
    SBD = "SBD"
    SCR = "SCR"
    SEK = "SEK"
    SGD = "SGD"
    SHP = "SHP"  # not supported by American Express
    SLE = "SLE"
    SOS = "SOS"
    SRD = "SRD"  # not supported by American Express
    STD = "STD"  # not supported by American Express
    SZL = "SZL"
    THB = "THB"
    TJS = "TJS"
    TOP = "TOP"
    TRY = "TRY"
    TTD = "TTD"
    TWD = "TWD"
    TZS = "TZS"
    UAH = "UAH"
    UGX = "UGX"
    UYU = "UYU"  # not supported by American Express
    UZS = "UZS"
    VND = "VND"
    VUV = "VUV"
    WST = "WST"
    XAF = "XAF"
    XCD = "XCD"
    XCG = "XCG"
    XOF = "XOF"  # not supported by American Express
    XPF = "XPF"  # not supported by American Express
    YER = "YER"
    ZAR = "ZAR"
    ZMW = "ZMW"


class Money(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Annotated[
        int,
        Field(
            description="The amount of currency in the currency's smallest unit, e.g. cents.",
            ge=0,
        ),
    ]
    currency: Currency

    def __str__(self) -> str:
        """Format the amount for display, e.g. ``$12.34``.

        The amount is held in the currency's smallest unit, so it is scaled by
        that currency's precision before formatting. Most currencies have two
        decimal places, but some such as JPY have none.

        :returns: The amount formatted with its currency, for display.
        """
        precision = get_currency_precision(self.currency.value)
        return format_currency(
            Decimal(self.amount).scaleb(-precision),
            self.currency.value,
            locale=DISPLAY_LOCALE,
        )


class MoneySerializer(JSONBSerializer[Money, dict[str, Any]]):
    """De/serialize the Money class to and from the database."""

    cache_ok = True

    def process_bind_param(self, value: Money | None, dialect: Dialect) -> dict[str, Any] | None:
        if value is not None:
            return value.model_dump()
        return None

    def process_result_value(self, value: dict[str, Any] | None, dialect: Dialect) -> Money | None:
        if value is not None:
            return Money.model_validate(value)
        return None
