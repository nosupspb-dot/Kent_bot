"""Safe human-readable presentation for Kent life enums."""

ACTIVITY_RU = {
    "sleeping": "спит",
    "morning_routine": "собирается утром",
    "commuting": "едет",
    "working": "работает в сервисе",
    "lunch": "обедает",
    "free": "отдыхает",
    "family": "проводит время с семьёй",
    "friends": "встретился с друзьями",
    "cycling": "катается на велосипеде",
    "tennis": "играет в теннис",
    "chores": "занимается бытовыми делами",
    "watching_event": "смотрит обзор гонок или спорта",
    "relaxing": "отдыхает",
}
LOCATION_RU = {
    "home": "дома",
    "garage": "в сервисе",
    "road": "в дороге",
    "café": "в кафе",
    "family_home": "у семьи",
    "friend_home": "у друзей",
    "tennis_court": "на теннисном корте",
    "cycling_route": "на велосипедном маршруте",
    "restaurant": "в ресторане",
}
MOOD_RU = {
    "calm": "спокоен",
    "focused": "сосредоточен",
    "tired": "немного устал",
    "good": "в хорошем настроении",
    "irritated": "немного раздражён, но держится спокойно",
    "relaxed": "расслаблен",
}
AVAILABILITY_RU = {
    "unavailable": "ответит позже",
    "limited": "может ответить не сразу",
    "normal": "может ответить с обычной паузой",
    "available": "обычно отвечает быстро",
}


def activity_ru(value: str) -> str:
    return ACTIVITY_RU.get(value, "занят")


def location_ru(value: str) -> str:
    return LOCATION_RU.get(value, "в обычном месте")


def mood_ru(value: str) -> str:
    return MOOD_RU.get(value, "спокоен")


def availability_ru(value: str) -> str:
    return AVAILABILITY_RU.get(value, "может ответить не сразу")
