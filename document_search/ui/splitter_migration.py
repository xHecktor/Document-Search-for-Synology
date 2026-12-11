"""One-time migration of old native splitter states to kit size preferences."""
from PySide6.QtCore import QByteArray,QDataStream

def migrate_splitter(settings,old_key,splitter):
    if not settings.contains(old_key):return
    state=settings.value(old_key)
    sizes=None
    if isinstance(state,(bytes,QByteArray)):
        stream=QDataStream(QByteArray(state))
        if stream.readInt32()==255 and stream.readInt32()==1:
            count=stream.readUInt32()
            if 0<count<=16:sizes=[stream.readInt32() for _ in range(count)]
    elif isinstance(state,(list,tuple)):
        try:sizes=[int(v) for v in state]
        except (ValueError,TypeError):pass
    if sizes and splitter.key and not settings.contains(splitter.key):settings.setValue(splitter.key,sizes)
    settings.remove(old_key)
