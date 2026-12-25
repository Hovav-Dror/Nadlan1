"""Separate inferred building addresses from floors reported for a sale."""


def location_note(flags):
    tags = set(str(flags).split(';'))
    notes = []
    if 'gazetteer_street' in tags:
        notes.append('רחוב לפי תת־חלקה בגזטיר, מספר הבית חסר')
    if 'nadlan_parcel' in tags:
        notes.append('כתובת משוערת לפי חלקה בנדל״ן לעם')
    if 'nadlan_street_house' in tags:
        notes.append('מספר בית משוער לפי רחוב תת־החלקה ועסקאות נוספות באותה חלקה')
    if 'archive_address' in tags:
        notes.append('כתובת לפי פרטי עסקה בארכיון')
    if 'archive_floor' in tags:
        notes.append('קומה לפי פרטי עסקה בארכיון')
    if 'archive_no_unit' in tags:
        notes.append('שיוך משוער ללא תת־חלקה')
    if 'govmap_parcel_deal' in tags:
        notes.append('שיוך משוער לפי פרטי עסקה ב־GovMap ללא תת־חלקה')
    return ' · '.join(notes)
