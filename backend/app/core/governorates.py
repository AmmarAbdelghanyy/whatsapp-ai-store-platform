"""Egypt's 27 governorates, stored as fixed codes in shipping zones, addresses and orders.

Customers write governorates in many ways ("القاهرة", "Cairo", "el qahera"). The agent maps
what they write to one of these codes and the backend validates it, so shipping fees never
depend on spelling (SRS 4.3, 4.6.5). Another country would mean another list.
"""

from enum import StrEnum
from typing import NamedTuple


class Governorate(StrEnum):
    CAIRO = "cairo"
    GIZA = "giza"
    ALEXANDRIA = "alexandria"
    QALYUBIA = "qalyubia"
    PORT_SAID = "port_said"
    SUEZ = "suez"
    ISMAILIA = "ismailia"
    DAMIETTA = "damietta"
    DAKAHLIA = "dakahlia"
    SHARQIA = "sharqia"
    GHARBIA = "gharbia"
    MONUFIA = "monufia"
    BEHEIRA = "beheira"
    KAFR_EL_SHEIKH = "kafr_el_sheikh"
    FAIYUM = "faiyum"
    BENI_SUEF = "beni_suef"
    MINYA = "minya"
    ASYUT = "asyut"
    SOHAG = "sohag"
    QENA = "qena"
    LUXOR = "luxor"
    ASWAN = "aswan"
    RED_SEA = "red_sea"
    NEW_VALLEY = "new_valley"
    MATROUH = "matrouh"
    NORTH_SINAI = "north_sinai"
    SOUTH_SINAI = "south_sinai"


class GovernorateNames(NamedTuple):
    arabic: str
    english: str


GOVERNORATE_NAMES: dict[Governorate, GovernorateNames] = {
    Governorate.CAIRO: GovernorateNames("القاهرة", "Cairo"),
    Governorate.GIZA: GovernorateNames("الجيزة", "Giza"),
    Governorate.ALEXANDRIA: GovernorateNames("الإسكندرية", "Alexandria"),
    Governorate.QALYUBIA: GovernorateNames("القليوبية", "Qalyubia"),
    Governorate.PORT_SAID: GovernorateNames("بورسعيد", "Port Said"),
    Governorate.SUEZ: GovernorateNames("السويس", "Suez"),
    Governorate.ISMAILIA: GovernorateNames("الإسماعيلية", "Ismailia"),
    Governorate.DAMIETTA: GovernorateNames("دمياط", "Damietta"),
    Governorate.DAKAHLIA: GovernorateNames("الدقهلية", "Dakahlia"),
    Governorate.SHARQIA: GovernorateNames("الشرقية", "Sharqia"),
    Governorate.GHARBIA: GovernorateNames("الغربية", "Gharbia"),
    Governorate.MONUFIA: GovernorateNames("المنوفية", "Monufia"),
    Governorate.BEHEIRA: GovernorateNames("البحيرة", "Beheira"),
    Governorate.KAFR_EL_SHEIKH: GovernorateNames("كفر الشيخ", "Kafr El Sheikh"),
    Governorate.FAIYUM: GovernorateNames("الفيوم", "Faiyum"),
    Governorate.BENI_SUEF: GovernorateNames("بني سويف", "Beni Suef"),
    Governorate.MINYA: GovernorateNames("المنيا", "Minya"),
    Governorate.ASYUT: GovernorateNames("أسيوط", "Asyut"),
    Governorate.SOHAG: GovernorateNames("سوهاج", "Sohag"),
    Governorate.QENA: GovernorateNames("قنا", "Qena"),
    Governorate.LUXOR: GovernorateNames("الأقصر", "Luxor"),
    Governorate.ASWAN: GovernorateNames("أسوان", "Aswan"),
    Governorate.RED_SEA: GovernorateNames("البحر الأحمر", "Red Sea"),
    Governorate.NEW_VALLEY: GovernorateNames("الوادي الجديد", "New Valley"),
    Governorate.MATROUH: GovernorateNames("مطروح", "Matrouh"),
    Governorate.NORTH_SINAI: GovernorateNames("شمال سيناء", "North Sinai"),
    Governorate.SOUTH_SINAI: GovernorateNames("جنوب سيناء", "South Sinai"),
}
