"""German decimal file sizes shared by every result presentation."""
from decimal import Decimal,ROUND_HALF_UP
from PySide6.QtCore import QObject


class FormattingTexts(QObject):
    pass


def exact_size(value):
    return FormattingTexts.tr("%1 bytes").replace("%1", f"{value:,}".replace(",", ".")) if value is not None else FormattingTexts.tr("Size unknown")


def file_size(value):
    if value is None:
        return FormattingTexts.tr("Size unknown")
    if value < 1000:
        return FormattingTexts.tr("%1 bytes").replace("%1", str(value))
    amount=Decimal(value)
    for unit in ('KB','MB','GB','TB','PB'):
        amount/=1000
        if amount < 1000 or unit=='PB':
            places=Decimal('1') if unit=='KB' else Decimal('0.1')
            return f'{amount.quantize(places,rounding=ROUND_HALF_UP)} {unit}'.replace('.',',')


def number(value,decimals=0):
    amount=Decimal(str(value)).quantize(Decimal(1).scaleb(-decimals),rounding=ROUND_HALF_UP)
    whole,dot,fraction=f'{amount:,.{decimals}f}'.partition('.')
    return whole.replace(',','.')+(','+fraction if dot else '')

def megabytes(value):return number(Decimal(value)/1000000,1)+' MB'
