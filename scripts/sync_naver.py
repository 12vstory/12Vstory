#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12V STORY: 공개 네이버 RSS/HTML -> 작업갤러리. 외부 AI/API 불필요."""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets'
DATA_JSON = ASSETS / 'naver-works.json'
DATA_JS = ASSETS / 'works-data.js'
BLOG_ID = 'uh2816'
RSS_URL = f'https://rss.blog.naver.com/{BLOG_ID}.xml'
MAX_IMAGES_PER_POST = 15
MAX_HISTORY = 300
SEOUL = ZoneInfo('Asia/Seoul')
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36',
    'Accept-Language': 'ko-KR,ko;q=0.9,en;q=0.6',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Referer': f'https://blog.naver.com/{BLOG_ID}',
}
# 장비/작업 이름의 명확한 표현을 우선. 일반적인 '스위치', '모터' 등은 약한 단서.
CATEGORY_RULES = {
    '올인원·카플레이': ['안드로이드올인원', '안드로이드오토', '카플레이', '올인원', '안드로이드모니터'],
    '후방카메라': ['후방카메라', '리어카메라', '후진카메라'],
    '블랙박스': ['블랙박스', '보조배터리', '파인뷰', '아이나비', 'qxd', 'lxq', 'lx9'],
    '옵틱글래스': ['옵틱글래스', '광각미러', '디밍', '미러글래스'],
    '사이드미러': ['사이드미러', '폴딩기어', '폴딩모터', '폴딩', '사이드리피터', '미러수리'],
    '순정옵션': ['순정옵션', '옵션시공', '오토라이트', '크루즈컨트롤', '크루즈', 'hud', '어라운드뷰', 'sbr'],
    '전장수리': ['비상등', '스위치', '인터페이스', '모니터화면', '화면불량', '모듈수리', '전장수리'],
}
# 명시적인 정보성 제목만 별도 분류. 수리/장착 사례에 쓰인 질문형 제목은 섣불리 분리하지 않는다.
INFO = re.compile(r'정보성|알아보기|알아두|원인은무엇|(?:되는|하는|나는|생기는|발생하는|되는지|하는지)\s*(?:이유|원인)|(?:관리|예방|점검|선택|구매|사용|확인)\s*(?:방법|요령|가이드)|(?:차이점|비교가이드)|전체\s*부품을\s*교체한다고요', re.I)
CASE = re.compile(r'입고|작업사례|수리사례|시공사례|장착사례|교체사례|수리완료|장착완료|교체완료|시공완료')
ACTION = re.compile(r'수리|교체|장착|시공|설치|매립|제거|연동|활성화|개조|작업')
KNOWN_CARS = [
    '로체이노베이션','아반떼HD 하이브리드','아반테XD스포츠','테슬라 사이버트럭',
    '그랜드 스타렉스','제네시스 G80','제네시스 DH','제네시스 BH','니로 하이브리드',
    '로체 이노베이션','더뉴쏘렌토','미니쿠퍼 R56','벤츠 GLC350e','BMW 320d e90',
    '도요타 FJ크루져','폴스타4','볼트EV','넥스트 스파크','그랜저HG','YF쏘나타',
    'DN8쏘나타','DN8 소나타','BMW 118','벤츠 GLC300','카마로','팰리세이드',
    '스타리아','스팅어','모하비','GV80','G80','G70','K9','K5','니로','포르테','CLA','폭스바겐','폴스타 4','볼트 EV',
    '그랜저IG 하이브리드','그랜저IG','그랜저TG','그랜저GN7','윈스톰','LF쏘나타','NF쏘나타','YF소나타','LF소나타',
    'K5 DL3','아반떼AD','아반떼HD','아반떼MD','아반떼CN7','싼타페TM','싼타페DM','포터2','포터II','봉고3','투싼ix',
    '더뉴카니발','카니발','쏘렌토','스포티지','셀토스','레이','모닝','쏘나타','그랜저','아반떼','싼타페','투싼',
    '폴스타2','폴스타 2','BMW 640','BMW G02','카이엔','스타렉스','코나','아이오닉5','아이오닉6','EV6','EV9',
]
ACTION_WORDS = [w for words in CATEGORY_RULES.values() for w in words] + ['안드로이드','전조등','led','수리','교체','장착','시공']
# 실제 작업을 추정하여 넣지 않는다. 기존 points 필드는 유지하되 새 글에는 본문 근거 문장만 넣는다.
session = requests.Session()
session.headers.update(HEADERS)

def get(url: str, *, timeout: int = 20, tries: int = 3) -> requests.Response:
    last = None
    for n in range(tries):
        try:
            r = session.get(url, timeout=timeout, allow_redirects=True)
            r.raise_for_status()
            return r
        except Exception as exc:
            last = exc
            if n + 1 < tries:
                time.sleep(1.2 * (n + 1))
    raise RuntimeError(f'요청 실패: {url} ({last})')

def clean_text(value: str) -> str:
    if not value:
        return ''
    value = html.unescape(str(value))
    if re.search(r'</?[A-Za-z][^>]*>', value):
        value = BeautifulSoup(value, 'html.parser').get_text(' ', strip=True)
    return re.sub(r'\s+', ' ', value.replace('\u200b',' ').replace('\ufeff',' ')).strip()

def norm(value: str) -> str:
    return re.sub(r'[^0-9a-z가-힣]+', '', clean_text(value).lower())

def clip(value: str, limit: int) -> str:
    value = clean_text(value)
    if len(value) <= limit:
        return value
    cut = value[:limit+1]
    ends = [m.end() for m in re.finditer(r'[.!?](?=\s|$)', cut) if m.end() >= limit * .6]
    if ends:
        return cut[:ends[-1]].strip()
    space = cut.rfind(' ')
    return cut[:space if space >= limit*.75 else limit-1].rstrip() + '…'

# 문단 구분을 유지하여 사진 캡션과 실제 작업 설명을 분리하기 쉽게 한다.
def post_text(raw) -> str:
    soup = BeautifulSoup(raw, 'html.parser') if isinstance(raw, str) else raw
    for node in soup.select('script, style, noscript, .se-oglink, .se-module-oglink, .se-module-map, .se-sticker, .se-module-sticker, .se-section-documentTitle, .se-section-video, .se-module-video'):
        if node.parent is not None:
            node.decompose()
    return soup.get_text('\n', strip=True)

def meaningful_text(raw: str, title: str) -> str:
    text = html.unescape(str(raw or '')).replace('\u200b',' ').replace('\ufeff',' ')
    if re.search(r'</?[A-Za-z][^>]*>', text):
        text = post_text(text)
    title = clean_text(title)
    text = re.sub(r'#[0-9A-Za-z가-힣_\-]+', '', text)
    text = re.sub(r'https?://\S+', '', text)
    lines = []
    for line in text.splitlines():
        s = clean_text(line)
        if not s or s == title or re.fullmatch(r'[\W_]+', s):
            continue
        if re.fullmatch(r'(?:사진|영상|동영상|작업사진|작업전|작업후)\s*\d*', s):
            continue
        if re.fullmatch(r'\d{4}[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2}\.?', s):
            continue
        if re.fullmatch(r'\d+\s*년\s*전\s*오늘', s):
            continue
        s = re.sub(r'^안녕하세요[.!?,\s]*', '', s)
        s = re.sub(r'^(?:(?:일산|고양|파주|김포)\s*)?(?:자동차\s*전장(?:\s*전문점)?\s*)?(?:12볼트스토리|12V\s*STORY)\s*입니다[.!?,\s]*', '', s, flags=re.I)
        if not s or re.fullmatch(r'(?:감사합니다|반갑습니다)[.!? ]*', s):
            continue
        if re.search(r'^(?:네이버\s*(?:예약|톡톡)|예약\s*바로가기|문의\s*전화|전화\s*문의|오시는\s*길|영업\s*시간|주소\s*[:：]|전화번호|공감|댓글|이웃추가)', s):
            continue
        if re.search(r'031[- .]?912[- .]?8812|송산로\s*499', s):
            continue
        lines.append(s)
    return '\n'.join(lines)

def normalize_image_url(url: str) -> str:
    url = html.unescape(str(url or '')).strip()
    if url.startswith('//'):
        url = 'https:' + url
    if not url.startswith(('http://','https://')):
        return ''
    p = urlparse(url)
    # 기존 CDN 주소를 유지하고 저해상도 blur 파라미터만 제거한다.
    q = p.query
    if re.fullmatch(r'type=w\d+_blur', q) or q == 'type=w1':
        q = ''
    return urlunparse((p.scheme,p.netloc,p.path,p.params,q,''))

def is_content_image(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or '').lower()
    if not any(host == h or host.endswith('.'+h) for h in ('pstatic.net','naver.net','naver.com')):
        return False
    u = (host+p.path).lower()
    return not any(x in u for x in ('profile','blogpf','sticker','emoticon','favicon','banner','/map/','/logo','/icon')) and not p.path.lower().endswith('.svg')

def image_url(img) -> str:
    for attr in ('data-lazy-src', 'data-src', 'data-original', 'src'):
        u = normalize_image_url(img.get(attr, ''))
        if is_content_image(u):
            return u
    return ''


def image_key(url: str) -> tuple[str, str]:
    p = urlparse(url)
    return p.netloc.lower(), p.path


def collect_images(container) -> list[str]:
    urls, seen = [], set()
    for img in container.find_all('img'):
        u = image_url(img)
        if u and image_key(u) not in seen:
            seen.add(image_key(u))
            urls.append(u)
    return urls[:MAX_IMAGES_PER_POST]


def ordered_blocks(container, title: str) -> list[dict]:
    """원문 DOM 순서대로 텍스트/이미지 블록만 추출. HTML 자체는 저장하지 않는다."""
    from bs4 import NavigableString, Tag, Comment
    blocks, buf, seen = [], [], set()
    boundary = {'p','div','section','article','blockquote','li','ul','ol','h1','h2','h3','h4','h5','h6','figure','tr','td','table','br'}
    skipped = {'script','style','noscript','iframe','video','audio','svg','button','figcaption'}
    skip_classes = {'se-oglink','se-module-oglink','se-module-map','se-section-map','se-sticker','se-module-sticker','se-section-documentTitle','se-section-video','se-module-video','se-section-oglink','se-section-sticker','se-caption','se-module-caption','se-image-caption','se-section-file','se-module-file'}
    def flush():
        if not buf:
            return
        raw = ''.join(buf); buf.clear()
        text = meaningful_text(raw, title)
        if text:
            blocks.append({'type':'text','text':text})
    def walk(node):
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            buf.append(str(node)); return
        if not isinstance(node, Tag):
            return
        classes = set(node.get('class', []))
        if node.name in skipped or classes & skip_classes or node.has_attr('hidden') or node.get('aria-hidden') == 'true':
            return
        if node.name == 'img':
            u = image_url(node)
            if u and image_key(u) not in seen and len(seen) < MAX_IMAGES_PER_POST:
                flush(); seen.add(image_key(u))
                blocks.append({'type':'image','src':u})
            return
        is_boundary = node.name in boundary
        if is_boundary:
            flush()
        for child in node.children:
            walk(child)
        if is_boundary:
            flush()
    walk(container); flush()
    # 단순 장식 이미지/빈 본문만 있는 경우 기존 상세페이지 방식을 사용한다.
    if not seen or not any(b['type']=='text' for b in blocks):
        return []
    return blocks

def extract_images_from_html(raw_html: str) -> list[str]:
    return collect_images(BeautifulSoup(raw_html or '', 'html.parser'))

def parse_log_no(link: str) -> str:
    m = re.search(r'/(\d{8,})/?(?:\?|$)', link or '')
    if m:
        return m.group(1)
    m = re.search(r'[?&]logNo=(\d+)', link or '')
    return m.group(1) if m else ''

def fetch_post_details(link: str, rss_description: str, title: str = '') -> tuple[str,list[str],str,list[dict]]:
    fallback_text = post_text(rss_description or '')
    fallback_images = extract_images_from_html(rss_description)
    log_no = parse_log_no(link)
    candidates = []
    if log_no:
        candidates += [f'https://m.blog.naver.com/{BLOG_ID}/{log_no}',f'https://blog.naver.com/PostView.naver?blogId={BLOG_ID}&logNo={log_no}']
    candidates.append(link)
    for url in dict.fromkeys(candidates):
        try:
            r = get(url, timeout=18, tries=2)
            soup = BeautifulSoup(r.text,'html.parser')
            container = soup.select_one('.se-main-container') or soup.select_one('#postViewArea') or soup.select_one('.se_component_wrap') or soup.select_one('article')
            if container is None:
                continue
            blocks = ordered_blocks(container, title)
            imgs = [b['src'] for b in blocks if b['type']=='image'] if blocks else collect_images(container)
            text = post_text(container)
            if not imgs:
                og = soup.find('meta',attrs={'property':'og:image'})
                u = normalize_image_url(og.get('content','')) if og else ''
                imgs = fallback_images or ([u] if is_content_image(u) else [])
            if len(clean_text(text)) >= 35:
                return text, imgs[:MAX_IMAGES_PER_POST], 'html', blocks
        except Exception as exc:
            print(f'[warn] 포스트 상세 읽기 실패 {url}: {exc}',file=sys.stderr)
    return fallback_text, fallback_images[:MAX_IMAGES_PER_POST], 'rss', []

def title_categories(title: str) -> list[tuple[int,int,str]]:
    t = norm(title)
    hits = []
    for cat, words in CATEGORY_RULES.items():
        matches = [(t.find(w),len(w),w) for w in words if w in t]
        if not matches:
            continue
        # 일반 브랜드/부품 단서보다 명시적인 장비명 우선.
        score = max(12 if w in ('후방카메라','리어카메라','후진카메라','블랙박스','안드로이드올인원','올인원','카플레이','사이드미러','옵틱글래스','광각미러','비상등','크루즈컨트롤','어라운드뷰') else 8 if len(w)>=4 else 5 for _,_,w in matches)
        pos = min(p for p,_,_ in matches)
        hits.append((score,pos,cat))
    # 올인원 제목의 후방카메라 연동은 보통 부수 기능. 후방카메라 자체 교체는 별도 작업으로 인정.
    if '올인원' in t or '카플레이' in t or '안드로이드모니터' in t:
        if re.search(r'(?:후방|리어|후진)카메라(?:순정)?(?:연동|유지|지원)',t):
            hits = [(s-10 if c=='후방카메라' else s,p,c) for s,p,c in hits]
    return sorted(hits,key=lambda x:(-x[0],x[1]))

def classify(title: str, body: str) -> str:
    t = clean_text(title)
    if INFO.search(t) and not CASE.search(norm(t)):
        return '자동차 정보'
    hits = title_categories(t)
    if hits:
        return hits[0][2]
    # 제목이 모호할 때만 정제된 본문으로 판단. 반복 홍보/태그는 제외.
    b = norm(meaningful_text(body,title))
    counts = []
    for cat,words in CATEGORY_RULES.items():
        matches = [w for w in words if w in b]
        if matches:
            strong = [w for w in matches if len(w)>=4 or w in ('비상등','올인원','폴딩','hud','sbr')]
            if strong:
                counts.append((sum(min(b.count(w),3)*min(len(w),6) for w in strong),cat))
    return max(counts,key=lambda x:x[0])[1] if counts else '기타작업'

def extract_car(title: str, category: str = '') -> str:
    if category == '자동차 정보':
        return '자동차 정보'
    t = clean_text(title)
    tl = norm(t)
    for car in sorted(KNOWN_CARS,key=lambda s:len(norm(s)),reverse=True):
        c = norm(car)
        if c in tl:
            # K5/K9 등의 짧은 영숫자 모델명이 다른 모델의 일부인 경우 방지.
            if re.fullmatch(r'[a-z]+\d+',c) and re.search(re.escape(c)+r'\d',tl) and not re.search(re.escape(c)+r'(?!\d)',tl):
                continue
            return car
    compact = re.sub(r'\s+','',t.lower())
    positions = [compact.find(w) for w in ACTION_WORDS if compact.find(w)>0]
    if positions:
        n=min(positions)
        i=0
        for j,ch in enumerate(t):
            if not ch.isspace():
                i+=1
                if i>=n:
                    prefix=t[:j+1]
                    break
        else:
            prefix=t
        prefix=re.sub(r'^[\[\(【].*?[\]\)】]\s*','',prefix).strip(' -|:/·')
        prefix=re.sub(r'^(?:일산|고양|파주|김포|운정|삼송)\s+','',prefix)
        if 1<len(prefix)<=24:
            return prefix
    return '작업차량'

# 원문 문장을 발췌하는 방식. 작업 결과, 시간, 증상 등을 생성하거나 추정하지 않는다.
SIGNALS = {
    'symptom': re.compile(r'증상|불량|고장|작동하지|안\s*(?:되|접|펴|보)|뿌옇|흐릿|먹통|백화|소음|입고|문의주|문의\s*주|요청'),
    'method': re.compile(r'탈거|분해|교체|장착|시공|설치|배선|연결|연동|부분\s*수리|조립|제거|점검|기판|부품'),
    'result': re.compile(r'정상|완료|테스트|확인했습니다|유지|개선|복원|선명|해결|정상적으로|작동합니다|작동하는'),
    'time': re.compile(r'(?:작업|소요|시공)\s*시간|\d+\s*(?:[~～\-–]\s*\d+\s*)?(?:시간|분)(?:\s*(?:정도|소요|내외|가량|걸렸))?'),
}
PROMO = re.compile(r'상담\s*(?:환영|문의|가능)|예약\s*(?:문의|가능|부탁)|문의\s*(?:부탁|주세요)|방문\s*예약|언제든지|부담\s*없이\s*문의|읽어주셔서|찾아주셔서\s*감사|공감.*댓글')

def sentences(body: str,title: str) -> list[str]:
    text = meaningful_text(body,title)
    units=[]; pending=''
    for line in text.splitlines():
        # SmartEditor가 한 문장을 여러 span으로 나눈 경우 짧은 조각을 연결.
        if pending:
            line=pending+' '+line; pending=''
        if len(line)<12 and not SIGNALS['time'].search(line) and not re.search(r'[.!?]$',line):
            pending=line
            continue
        parts=re.split(r'(?<=[.!?])\s+|(?<=습니다)\s+(?=[가-힣A-Za-z])|(?<=했어요)\s+(?=[가-힣A-Za-z])',line)
        for part in parts:
            s=clean_text(part)
            if (len(s)<8 and not SIGNALS['time'].search(s)) or PROMO.search(s):
                continue
            if len(s)>350:
                # 마침표 없는 장문은 단어 경계에서만 나누기.
                while len(s)>350:
                    cut=s.rfind(' ',0,300)
                    if cut<100:
                        break
                    units.append(s[:cut].strip())
                    s=s[cut:].strip()
            if s:
                units.append(s)
    if pending and SIGNALS['time'].search(pending):
        units.append(pending)
    seen=set(); out=[]
    for s in units:
        k=norm(s)
        if k and k not in seen:
            seen.add(k); out.append(s)
    return out

def select_summary(units: list[str], category: str, limit: int = 300) -> str:
    if not units:
        return ''
    words=CATEGORY_RULES.get(category,[])
    def score(s,kind):
        n=norm(s)
        return (3*any(w in n for w in words)+min(len(s),130)/130+1.5*bool(re.search(r'했습니다|됩니다|있습니다|입니다|했으며',s)))
    picked=set(); total=0
    for kind in ('symptom','method','result','time'):
        if any(SIGNALS[kind].search(units[i]) for i in picked):
            continue
        candidates=[i for i,s in enumerate(units) if i not in picked and SIGNALS[kind].search(s) and len(s)<=limit-total-(1 if picked else 0)]
        if candidates:
            i=max(candidates,key=lambda i:(score(units[i],kind),-i))
            picked.add(i); total+=len(units[i])+1
    if not picked:
        return clip(' '.join(units),limit)
    # 여유가 있으면 핵심 문장 한두 개 추가. 출처의 순서를 보존한다.
    if total<160:
        for i,s in enumerate(units):
            if i not in picked and total+len(s)+1<=limit:
                picked.add(i); total+=len(s)+1
                if total>=200:
                    break
    return clip(' '.join(units[i] for i in sorted(picked)),limit)

def build_summary(title: str, body: str, category: str) -> tuple[str,str]:
    units=sentences(body,title)
    if not units:
        return (f'{title} — 자세한 내용은 네이버 블로그 원문에서 확인해 주세요.', '')
    summary=select_summary(units,category)
    # 상세 설명은 원문 순서 중심, 최대 1200자. 후반의 결과/소요시간도 공간을 확보한다.
    full=' '.join(units)
    if len(full)<=1200:
        return summary,full
    tail=[i for i,s in enumerate(units) if SIGNALS['time'].search(s) or SIGNALS['result'].search(s)]
    reserved=[]; used=0
    for i in reversed(tail):
        if len(units[i])+used+1<=320:
            reserved.append(i);used+=len(units[i])+1
    chosen=set(reserved)
    for i,s in enumerate(units):
        if i not in chosen and used+len(s)+1<=1200:
            chosen.add(i);used+=len(s)+1
        elif i not in chosen:
            break
    description=' '.join(units[i] for i in sorted(chosen))
    return summary, description or clip(full,1200)

def rss_items(xml_text: str) -> list[dict]:
    root=ET.fromstring(xml_text); result=[]
    for item in root.findall('./channel/item'):
        def val(tag: str) -> str:
            node=item.find(tag)
            return (node.text or '').strip() if node is not None and node.text else ''
        result.append({'title':clean_text(val('title')),'link':val('link') or val('guid'),'description':val('description'),'pubDate':val('pubDate'),'category':clean_text(val('category')),'tags':[clean_text(x.text or '') for x in item.findall('tag') if clean_text(x.text or '')]})
    return result

def date_iso(pubdate: str) -> str:
    try:
        dt=parsedate_to_datetime(pubdate)
        if dt.tzinfo is None:
            dt=dt.replace(tzinfo=SEOUL)
        return dt.astimezone(SEOUL).date().isoformat()
    except Exception:
        return datetime.now(SEOUL).date().isoformat()

def make_id(link: str) -> str:
    log_no=parse_log_no(link)
    return f'naver-{log_no}' if log_no else 'naver-'+hashlib.sha1(link.encode('utf-8')).hexdigest()[:14]

def load_history() -> list[dict]:
    if not DATA_JSON.exists():
        return []
    # 파일 손상/읽기 실패 시 중단. 빈 목록으로 덮어쓰지 않는다.
    data=json.loads(DATA_JSON.read_text(encoding='utf-8'))
    if not isinstance(data,list) or any(not isinstance(w,dict) or not w.get('id') for w in data):
        raise RuntimeError('기존 naver-works.json 형식 오류: 데이터 보호를 위해 동기화 중단')
    return data

def create_work(item: dict) -> dict:
    title=item['title'] or '12V STORY 작업사례';link=item['link']
    body,images,quality,blocks=fetch_post_details(link,item.get('description',''),title)
    category=classify(title,body)
    summary,description=build_summary(title,body,category)
    car=extract_car(title,category)
    tags=[]
    for t in [car,category,*item.get('tags',[])]:
        t=clean_text(t).lstrip('#')
        if t and t not in tags:
            tags.append(t)
    return {'id':make_id(link),'date':date_iso(item.get('pubDate','')),'category':category,'car':car,'title':title,'summary':summary,'description':description,'points':[], 'images':images,'captions':[], 'contentBlocks':blocks,'blog':link,'tags':tags[:8],'source':'naver','contentSource':quality}

def correct_old_category(w: dict) -> dict:
    # RSS에서 빠진 글은 재수집하지 않는다. 명확한 제목 분류 오류만 수정한다.
    title=w.get('title','')
    hits=title_categories(title)
    is_info=bool(INFO.search(clean_text(title)) and not CASE.search(norm(title)))
    if not is_info and (not hits or hits[0][0]<8):
        return w
    cat='자동차 정보' if is_info else hits[0][2]
    if cat==w.get('category'):
        return w
    result=dict(w);old_cat=w.get('category');result['category']=cat
    result['tags']=list(dict.fromkeys([cat,*[t for t in (w.get('tags') or []) if t!=old_cat]]))[:8]
    # 이전 카테고리의 일반 참고 문구는 실제 작업 근거가 아니므로 제거.
    result['points']=[]
    if is_info:
        result['car']='자동차 정보'
    print(f'  [분류 수정] {old_cat} → {cat}: {title}')
    return result

def merge_history(old: list[dict],fresh: list[dict]) -> list[dict]:
    merged={w['id']:correct_old_category(w) for w in old}
    for w in fresh:
        prev=merged.get(w['id'],{});w=dict(w)
        if prev:
            # 원문 차단 또는 부분 수집 때 이전 순서 데이터까지 함께 보호한다.
            prev_blocks=prev.get('contentBlocks') or []
            old_count=len(prev.get('images') or [])
            new_count=len(w.get('images') or [])
            if prev_blocks and (not w.get('contentBlocks') or new_count<old_count):
                for key in ('contentBlocks','images','captions','description','summary','contentSource'):
                    if key in prev:
                        w[key]=prev[key]
            elif new_count<old_count:
                # 이전 이미지가 더 많지만 배치 순서가 알려지지 않은 경우 기존 표시 방식 사용.
                w['contentBlocks']=[]
            # RSS 폴백이나 부분 응답으로 기존 본문/사진이 축소되는 경우 보호.
            if len(w.get('images') or [])<len(prev.get('images') or []):
                w['images']=prev['images'];w['captions']=prev.get('captions',[])
            if prev.get('description') and (len(w.get('description') or '')<30 or (w.get('contentSource')=='rss' and len(w.get('description') or '')<len(prev['description']))):
                w['description']=prev['description'];w['summary']=prev.get('summary',w['summary'])
                w['contentSource']=prev.get('contentSource','retained')
            if w.get('contentSource')=='rss' and not title_categories(w['title']) and w['category']=='기타작업' and prev.get('category'):
                w['category']=prev['category']
            if w.get('car')=='작업차량' and prev.get('car'):
                w['car']=prev['car']
            if w['category']!=prev.get('category'):
                print(f"  [분류 수정] {prev.get('category')} → {w['category']}: {w['title']}")
        merged[w['id']]=w
    works=sorted(merged.values(),key=lambda x:(x.get('date',''),x.get('id','')),reverse=True)
    return works[:max(MAX_HISTORY,len(old))]

def write_outputs(works: list[dict]) -> bool:
    ASSETS.mkdir(parents=True,exist_ok=True)
    payload=json.dumps(works,ensure_ascii=False,indent=2)
    # 실질 데이터가 바뀌지 않으면 시간만 갱신하여 커밋하지 않는다.
    if DATA_JSON.exists() and DATA_JS.exists():
        old=json.loads(DATA_JSON.read_text(encoding='utf-8'))
        current_js=DATA_JS.read_text(encoding='utf-8')
        if old==works and f'window.WORKS_DATA = {payload};' in current_js:
            return False
    now=datetime.now(SEOUL).strftime('%Y-%m-%d %H:%M')
    sync={'updatedAt':now,'count':len(works),'source':'NAVER BLOG RSS','blogId':BLOG_ID}
    js='/* 자동 생성 파일입니다. scripts/sync_naver.py가 갱신합니다. */\n'+f'window.WORKS_SYNC = {json.dumps(sync,ensure_ascii=False)};\n'+f'window.WORKS_DATA = {payload};\n'
    # 완성된 두 파일을 임시 파일에 기록한 후 교체한다.
    jtmp=DATA_JSON.with_suffix('.json.tmp');stmp=DATA_JS.with_suffix('.js.tmp')
    jtmp.write_text(payload+'\n',encoding='utf-8');stmp.write_text(js,encoding='utf-8')
    jtmp.replace(DATA_JSON);stmp.replace(DATA_JS)
    return True

def main() -> int:
    old=load_history()
    print(f'[12V STORY] RSS 확인: {RSS_URL}')
    r=get(RSS_URL,timeout=25,tries=3)
    items=rss_items(r.content.decode('utf-8',errors='replace'))
    if not items:
        raise RuntimeError('RSS에서 게시글을 찾지 못했습니다. 네이버 RSS 공개 설정을 확인해주세요.')
    print(f'[12V STORY] RSS 최근 글 {len(items)}건 발견')
    fresh=[]
    for idx,item in enumerate(items,1):
        if not item.get('link'):
            continue
        w=create_work(item);fresh.append(w)
        print(f"  {idx:02d}. [{w['category']}] {w['title']} / 사진 {len(w['images'])}장 / {w['contentSource']}")
        time.sleep(.25)
    if not fresh:
        raise RuntimeError('유효한 RSS 게시글 링크가 없습니다. 기존 데이터 보호를 위해 중단합니다.')
    works=merge_history(old,fresh)
    changed=write_outputs(works)
    print(f"[12V STORY] 완료: 홈페이지 작업 {len(works)}건 / {'갱신' if changed else '변경 없음'}")
    return 0

if __name__=='__main__':
    raise SystemExit(main())
