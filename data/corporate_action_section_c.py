"""
data/corporate_action_section_c.py

CA-COMBINED section C (numbers 70-85 of the evidence list): notices whose stored row the owner has NOT had changed, because nothing settles it. A
refresh never appends a split or bonus factor for one of these (symbol, ex_date): a reworded notice would change prices by the back door.
"""
SECTION_C = frozenset({
    ("3PLAND", "2008-03-11"), ("ASTRAZEN", "2006-06-15"), ("BIRLAMONEY", "2008-07-11"), ("CORALHUB", "2009-02-27"),
    ("DELTACORP", "2008-01-15"), ("GUJNRECOKE", "2010-05-06"), ("JISLJALEQS", "2011-11-08"), ("KGL", "2008-04-04"),
    ("KMSUGAR", "2010-03-26"), ("MONNETISPA", "2018-08-29"), ("NIRMA", "2007-03-14"), ("RADIOCITY", "2023-01-13"),
    ("SHREEKRPET", "2000-08-23"), ("SUNTV", "2007-07-23"), ("TVSHLTD", "2023-03-24"), ("UTIUS64-CI", "2002-10-25"),
})
