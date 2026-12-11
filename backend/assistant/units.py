"""Recognize measurement units in all UI languages, without inferring units."""
import re

ALIASES = {
 'Pa':'Pa', '帕':'Pa', '帕斯卡':'Pa', 'Па':'Pa', 'pascal':'Pa', 'pascals':'Pa',
 'kPa':'kPa', '千帕':'kPa', 'кПа':'kPa', 'kilopascal':'kPa', 'kilopascals':'kPa',
 'MPa':'MPa', '兆帕':'MPa', 'МПа':'MPa', 'megapascal':'MPa', 'megapascals':'MPa',
 'bar(a)':'bar(a)', 'bar':'bar', 'бар':'bar', 'psi':'psi',
 'degC':'degC', '°C':'degC', '° C':'degC', '℃':'degC', '摄氏度':'degC', '摄氏':'degC',
 'degrees Celsius':'degC', 'degree Celsius':'degC', 'градусов Цельсия':'degC',
 't/h':'t/h', 'т/ч':'t/h', '吨/小时':'t/h', 'kg/h':'kg/h', 'кг/ч':'kg/h',
 'kg/s':'kg/s', 'кг/с':'kg/s', '%':'%', 'kg':'kg', 'кг':'kg', 't':'t',
 'MJ':'MJ', 'МДж':'MJ', 'kJ':'kJ', 'J':'J', 'kW':'kW', 'MW':'MW', 'K':'K',
}
_PARTS = sorted(ALIASES,key=len,reverse=True)
PATTERN = re.compile(r'(?<![A-Za-zА-Яа-яЁё])(?:'+ '|'.join(re.escape(x) for x in _PARTS)+r')(?![A-Za-zА-Яа-яЁё])',re.I)


def mentions(text):
    # Unrecognized casing stays unrecognized: mPa must not become MPa.
    return [ALIASES.get(match.group(),match.group()) for match in PATTERN.finditer(text)]


def cited_units(values):
    return {ALIASES[value] for value in values if isinstance(value,str) and value in ALIASES}
