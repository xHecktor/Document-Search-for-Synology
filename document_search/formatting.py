"""German decimal file sizes shared by every result presentation."""
from decimal import Decimal,ROUND_HALF_UP


def exact_size(value):
    return f'{value:,} Bytes'.replace(',','.') if value is not None else 'Größe unbekannt'


def file_size(value):
    if value is None:
        return 'Größe unbekannt'
    if value < 1000:
        return f'{value} Bytes'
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
