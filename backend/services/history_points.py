"""Parcel and unit lookup for the displayed sample, including older and partial sales."""
from collections import defaultdict
from pathlib import Path
import re
from zipfile import ZipFile

import numpy as np

from .calculations import CalculationServiceError

INDEX = Path(__file__).with_name('history_points.zip')
CODE = re.compile(r'(\d{1,8})-(\d{1,8})(?:-(\d{1,8}))?')


def resolve(keys):
    if not isinstance(keys, list) or len(keys)>5000 or any(not isinstance(k,str) or len(k)>48 for k in keys):
        raise CalculationServiceError('אפשר למפות עד 5,000 מזהי חלקות בכל תצוגה.')
    if not INDEX.exists():
        raise CalculationServiceError('אינדקס החלקות אינו זמין.')
    blocks=defaultdict(list)
    result=[None]*len(keys)
    for i,key in enumerate(keys):
        match=CODE.fullmatch(key.strip())
        if match:
            g,p,u=map(int,match.groups('0'))
            if 0<g<1000000 and 0<p<100000 and u<100000:
                blocks[str(g//100)].append((i,g,p,u))
    with ZipFile(INDEX) as archive:
        for block, items in blocks.items():
            if block not in archive.NameToInfo:
                continue
            a=np.frombuffer(archive.read(block),dtype='<i4').reshape(5,-1)
            codes=(a[0].astype('int64')*100000+a[1])*100000+a[2]
            for i,g,p,u in items:
                prefix=(g*100000+p)*100000
                pos=codes.searchsorted(prefix)
                if pos<len(codes) and codes[pos]==prefix:
                    grade=3
                elif u:
                    pos=codes.searchsorted(prefix+u)
                    if pos>=len(codes) or codes[pos]!=prefix+u:
                        continue
                    grade=2
                else:
                    continue
                result[i]=[float(a[3,pos])/1e5,float(a[4,pos])/1e5,grade]
    return result
