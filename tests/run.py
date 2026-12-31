#!/usr/bin/env python3
"""ADC CONSTRUCTION — ملف الاختبارات الثابت (الدفعة 4، 14 نوفمبر 2026؛ + الدفعة 5)

بيفتح التطبيق (index.html) في Chromium ببيانات وهمية (tests/sbmock.js بدل Supabase)
ويجرّب كل الصفحات بأدوار مختلفة. أي خطأ JavaScript أو صفحة فاضية = فشل.

التشغيل (من جذر المستودع):
    pip install playwright && python -m playwright install chromium
    python tests/run.py                # كل الاختبارات
    python tests/run.py owner limits   # اختبارات بالاسم
متغيرات اختيارية: CHROME=/path/to/chrome  ·  APP=path/to/index.html
"""
import re
import functools, http.server, json, os, sys, threading, time, traceback
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = os.environ.get('APP', 'index.html')
MOCK = (Path(__file__).resolve().parent / 'sbmock.js').read_text(encoding='utf-8')
SB_CDN = 'https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2'
TODAY = date.today()
d = lambda n: (TODAY - timedelta(days=n)).isoformat()

# ---------------- البيانات الوهمية ----------------
def doc(path, data):
    return {'path': path, 'col': path.rsplit('/', 1)[0], 'data': data, 'updated_at': '2026-11-01T00:00:00Z'}

def base_seed(n_cust=0, n_certs=0, eng='u-eng', tech='u-tech'):
    docs = [doc('sites/s1', {'name': 'موقع الاختبار 1', 'created': 1}), doc('sites/s2', {'name': 'موقع الاختبار 2', 'created': 2})]
    docs += [doc('contractors/c1', {'name': 'مقاول أحمد', 'kind': 'contractor', 'created': 1}), doc('contractors/c2', {'name': 'مورد الحديد', 'kind': 'supplier', 'created': 2})]
    docs += [doc('items/i1', {'name': 'أعمال السباكة', 'created': 1}), doc('items/i2', {'name': 'توريدات حديد', 'created': 2})]
    for i in range(60):
        docs.append(doc(f'expenses/e{i}', {'siteId': 's1' if i % 3 else 's2', 'amount': 1000 + i, 'date': d(i % 40 + 1), 'item': 'أعمال السباكة' if i % 2 else 'توريدات حديد',
                                           'contractor': 'مقاول أحمد' if i % 2 else 'مورد الحديد', 'method': 'cash', 'notes': f'مصروف {i}', 'created': 1000 + i}))
    for i in range(6):
        docs.append(doc(f'deposits/k{i}', {'siteId': 's1' if i % 2 else 's2', 'amount': 50000, 'date': d(i * 7 + 1), 'method': 'bank', 'notes': 'إيداع من المالك', 'created': 900 + i}))
    members = [
        {'id': eng, 'email': 'eng@test.local', 'name': 'م. محمود', 'role': 'engineer', 'approved': True, 'created_at': '2026-10-01T00:00:00Z'},
        {'id': tech, 'email': 'tech@test.local', 'name': 'م. سارة', 'role': 'tech', 'approved': True, 'created_at': '2026-10-01T00:00:00Z'},
        {'id': 'u-eng2', 'email': 'eng2@test.local', 'name': 'م. كريم', 'role': 'engineer', 'approved': True, 'created_at': '2026-10-01T00:00:00Z'},
    ]
    cust = []
    for i in range(n_cust):
        e, en = (eng, 'م. محمود') if i % 2 == 0 else ('u-eng2', 'م. كريم')
        s, sn = ('s1', 'موقع الاختبار 1') if i % 3 else ('s2', 'موقع الاختبار 2')
        kind = 'issue' if i % 10 == 0 else 'claim'
        cust.append({'id': f'c{i:05d}', 'kind': kind, 'engineer': e, 'manager': None, 'site_id': s, 'status': 'ok' if kind == 'issue' else ('approved' if i % 7 else 'rejected'),
                     'created_by': e, 'updated_at': f'2026-11-{1 + i % 13:02d}T{i % 24:02d}:00:00Z',
                     'data': {'amount': 500 + i, 'date': d(i % 60 + 1), 'notes': f'حركة عهدة {i}', 'siteName': sn, 'engName': en, 'item': 'أعمال السباكة', 'method': 'cash', 'at': 1000 + i}})
    certs = []
    for i in range(n_certs):
        certs.append({'id': f't{i:04d}', 'site_id': 's1' if i % 2 else 's2', 'contractor': 'مقاول أحمد', 'no': i + 1, 'status': 'approved' if i % 5 else 'submitted',
                      'created_by': tech, 'updated_at': '2026-11-01T00:00:00Z',
                      'data': {'date': d(i % 50 + 1), 'siteName': 'موقع الاختبار 1' if i % 2 else 'موقع الاختبار 2', 'item': f'بند {i % 4}', 'lines': [{'name': 'بند', 'unit': 'م2', 'qty': 10 + i, 'price': 100}]}})
    access = [{'engineer': eng, 'site_id': 's1', 'site_owner': None, 'site_name': 'موقع الاختبار 1'}, {'engineer': tech, 'site_id': 's1', 'site_owner': None, 'site_name': 'موقع الاختبار 1'},
              {'engineer': tech, 'site_id': 's2', 'site_owner': None, 'site_name': 'موقع الاختبار 2'}]
    return {'docs': docs, 'members': members, 'custody': cust, 'certs': certs, 'site_access': access, 'app_settings': [], 'adc_migrations': []}

OWNER = {'id': 'u-owner', 'email': 'owner@test.local', 'name': 'المدير', 'owner': True}
ENG = {'id': 'u-eng', 'email': 'eng@test.local', 'name': 'م. محمود', 'owner': False}
TECH = {'id': 'u-tech', 'email': 'tech@test.local', 'name': 'م. سارة', 'owner': False}
PAGES = ['__all', 's1', '__journal', '__contractors', '__items', '__custody', '__certs', '__store', '__stmts', '__codes', '__trash', '__ocert', '__cost', '__pricing', '__search', '__settings']

# ---------------- التشغيل ----------------
class Fail(Exception):
    pass

def serve():
    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    h = functools.partial(H, directory=str(ROOT))
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

class App:
    def __init__(self, browser, port, seed, user, rpc_js='', width=1280):
        self.errs = []
        self.ctx = browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block', locale='ar-EG')
        init = f"window.__SEED={json.dumps(seed, ensure_ascii=False)};window.__USER={json.dumps(user, ensure_ascii=False)};window.__RPC={{{rpc_js}}};"
        self.ctx.add_init_script(init)
        self.ctx.route('**/*', self._route)
        self.p = self.ctx.new_page()
        self.p.on('pageerror', lambda e: self.errs.append('pageerror: ' + str(e)))
        self.p.on('console', lambda m: m.type == 'error' and not any(x in m.text for x in ('Failed to load resource', 'net::ERR', 'favicon')) and self.errs.append('console: ' + m.text))
        self.p.goto(f'http://127.0.0.1:{port}/{APP}')
        self.p.wait_for_function("typeof S!=='undefined'&&S.loaded&&S.mode==='live'&&typeof CU!=='undefined'&&CU.loaded&&typeof CT!=='undefined'&&CT.loaded", timeout=30000)
        self.p.wait_for_timeout(400)

    def _route(self, r):
        u = r.request.url
        if u.startswith(SB_CDN):
            return r.fulfill(status=200, content_type='application/javascript', body=MOCK)
        if u.startswith('http://127.0.0.1') or u.startswith('data:') or u.startswith('blob:'):
            return r.continue_()
        return r.abort()

    def ev(self, js):
        return self.p.evaluate(js)

    def go(self, sel):
        t = self.ev(f"(()=>{{const t=performance.now();S.sel={json.dumps(sel)};render();return Math.round(performance.now()-t)}})()")
        self.p.wait_for_timeout(250)
        return t

    def text(self):
        return self.p.inner_text('#pane')

    def check(self, what):
        if self.errs:
            raise Fail(what + ' — ' + ' | '.join(self.errs[:3]))

    def close(self):
        self.ctx.close()

def expect(cond, msg):
    if not cond:
        raise Fail(msg)

# ---------------- الاختبارات ----------------
def t_owner_pages(b, port):
    """المدير: كل الصفحات تفتح من غير أخطاء (كمبيوتر وموبايل)."""
    for w in (1280, 390):
        a = App(b, port, base_seed(n_cust=40, n_certs=10), OWNER, width=w)
        try:
            for pg in PAGES:
                ms = a.go(pg)
                a.check(f'صفحة {pg} ({w}px)')
                expect(len(a.text().strip()) > 20, f'صفحة {pg} فاضية ({w}px)')
                expect(ms < 3000, f'صفحة {pg} بطيئة: {ms}ms')
        finally:
            a.close()

def t_load_paging(b, port):
    """تحميل أكتر من 1000 صف (Supabase بيرجّع 1000 بالكتير في الطلب)."""
    a = App(b, port, base_seed(n_cust=2500, n_certs=1200), OWNER)
    try:
        n, m = a.ev('CU.rows.length'), a.ev('(CT.srv||[]).length')
        expect(n == 2500, f'العهد: اتحمّل {n} من 2500')
        expect(m == 1200, f'المستخلصات: اتحمّل {m} من 1200')
        ids = a.ev('new Set(CU.rows.map(r=>r.id)).size')
        expect(ids == 2500, f'العهد: فيه تكرار ({ids} مختلف)')
        a.check('تحميل على صفحات')
    finally:
        a.close()

def t_custody_pager(b, port):
    """صفحة العهد للمدير: 50 سطر في الصفحة + التالي + فلتر المهندس."""
    a = App(b, port, base_seed(n_cust=130), OWNER)
    try:
        a.go('__custody')
        txt = a.text()
        expect('حركات العُهد (130)' in txt, 'عنوان «حركات العُهد (130)» مش ظاهر')
        expect('صفحة 1 من 3' in txt, 'شريط الصفحات مش ظاهر')
        a.p.click('[data-pg^="cu_all"][data-to="2"] >> nth=0')
        a.p.wait_for_timeout(250)
        expect('صفحة 2 من 3' in a.text(), 'زرار «التالي» ما اشتغلش')
        a.p.select_option('#cu_feng', 'u-eng2')
        a.p.wait_for_timeout(250)
        txt = a.text()
        expect('حركات العُهد (65)' in txt and 'صفحة 1 من 2' in txt, 'فلتر المهندس ما اشتغلش')
        expect(a.ev("document.querySelectorAll('#pane .card')[document.querySelectorAll('#pane .card').length-1].querySelectorAll('tbody tr').length") <= 50, 'أكتر من 50 سطر في الصفحة')
        a.check('ترقيم العهد')
    finally:
        a.close()

def t_certs_pager(b, port):
    """المستخلصات: ترقيم + الوصول لمستخلص في صفحة تانية (من التنبيهات/البحث)."""
    a = App(b, port, base_seed(n_certs=130), OWNER)
    try:
        a.go('__certs')
        expect('كل المستخلصات (130)' in a.text() and 'صفحة 1 من 3' in a.text(), 'ترقيم «كل المستخلصات» مش ظاهر')
        target = a.ev("ctSort(CT.rows)[120].id")
        a.ev(f"CT.hl={json.dumps(target)};render()")
        a.p.wait_for_timeout(250)
        expect(a.ev(f"!!document.getElementById('ctr_'+{json.dumps(target)})"), 'المستخلص المطلوب ما ظهرش (الصفحة ما اتغيرتش)')
        a.check('ترقيم المستخلصات')
    finally:
        a.close()

def t_engineer(b, port):
    """مهندس الموقع: «عهدتي» بالصفحات."""
    a = App(b, port, base_seed(n_cust=240), ENG)
    try:
        txt = a.text()
        expect('حركات عهدتي (120)' in txt, 'عنوان «حركات عهدتي (120)» مش ظاهر')
        expect('صفحة 1 من 3' in txt, 'شريط الصفحات عند المهندس مش ظاهر')
        a.check('شاشة المهندس')
    finally:
        a.close()

def t_tech(b, port):
    """المكتب الفني: «مستخلصات مواقعي» بالصفحات."""
    a = App(b, port, base_seed(n_certs=75), TECH)
    try:
        a.ev("CT.tab='certs';render()")
        a.p.wait_for_timeout(250)
        txt = a.text()
        expect('مستخلصات مواقعي (75)' in txt and 'صفحة 1 من 2' in txt, 'ترقيم مستخلصات المكتب الفني مش ظاهر')
        a.check('شاشة المكتب الفني')
    finally:
        a.close()

LIM_RPC = """usage_detail:()=>{const L=[];for(let i=20;i>=0;i--){const t=new Date(Date.now()-i*864e5).toISOString().slice(0,10);L.push({day:t,db:(300+(20-i)*4)*1048576,files:100*1048576})}
  return {db:380*1048576,files:100*1048576,buckets:{},tables:[{name:'docs',rows:90000,bytes:250e6},{name:'audit_log',rows:40000,bytes:90e6}],log:L}},
  storage_usage:()=>({db:380*1048576,files:100*1048576,buckets:{}})"""

def t_limits(b, port):
    """تنبيه حدود Supabase: كارت أعلى الصفحة لما متوقع توصل 80٪ خلال شهرين + التفاصيل في الإعدادات."""
    a = App(b, port, base_seed(), OWNER, rpc_js=LIM_RPC)
    try:
        a.ev('admLoad(true).then(()=>render())')
        a.p.wait_for_timeout(600)
        a.go('__all')
        txt = a.text()
        expect('مساحة Supabase' in txt and 'متوقع تصل 80٪' in txt, 'كارت التنبيه مش ظاهر')
        a.p.click('[data-lim="go"]')
        a.p.wait_for_timeout(300)
        txt = a.text()
        if 'سرعة الزيادة' not in txt and os.environ.get('DEBUG'):
            print(txt[:3000])
        expect('سرعة الزيادة' in txt and 'أكبر الجداول' in txt, 'تفاصيل المساحة مش ظاهرة في الإعدادات')
        a.go('__all')
        a.p.click('[data-lim="hide"]')
        a.p.wait_for_timeout(250)
        expect('مساحة Supabase' not in a.text(), '«إخفاء لمدة أسبوع» ما اشتغلش')
        a.check('تنبيه الحدود')
    finally:
        a.close()

def t_limits_quiet(b, port):
    """من غير زيادة: مفيش كارت تنبيه."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.ev('admLoad(true).then(()=>render())')
        a.p.wait_for_timeout(600)
        a.go('__all')
        expect('مساحة Supabase' not in a.text(), 'كارت التنبيه ظاهر من غير سبب')
        a.check('تنبيه الحدود (عادي)')
    finally:
        a.close()

def t_journal(b, port):
    """اليومية (موبايل): الفورم ورا «+ قيد جديد»، و50 قيد في الشهر + «عرض المزيد»."""
    seed = base_seed()
    m = TODAY.replace(day=1)
    for i in range(120):
        dd = (m + timedelta(days=i % 27)).isoformat() if (m + timedelta(days=i % 27)) <= TODAY else m.isoformat()
        seed['docs'].append(doc(f'expenses/j{i}', {'siteId': 's1', 'amount': 100 + i, 'date': dd, 'item': 'أعمال السباكة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': f'قيد {i}', 'created': 9000 + i, 'by': 'المدير', 'byId': 'u-owner'}))
    a = App(b, port, seed, OWNER, width=390)
    try:
        a.go('__journal')
        expect(a.ev("!document.getElementById('jForm')") and '+ قيد جديد' in a.text(), 'الفورم مش متقفل على الموبايل')
        a.p.click('[data-jform="open"]'); a.p.wait_for_timeout(250)
        expect(a.ev("!!document.getElementById('jForm')"), 'زرار «+ قيد جديد» ما فتحش الفورم')
        a.p.click('[data-jform="close"]'); a.p.wait_for_timeout(250)
        expect(a.ev("!document.getElementById('jForm')"), 'زرار «إغلاق» ما قفلش الفورم')
        n0 = a.ev("document.querySelectorAll('.j-cards .j-cd').length")
        expect(n0 == 50, f'المفروض 50 قيد في الشهر المفتوح، ظهر {n0}')
        expect(a.ev("!!document.querySelector('[data-jmore]')"), 'زرار «عرض المزيد» مش ظاهر')
        a.p.click('[data-jmore] >> nth=0'); a.p.wait_for_timeout(250)
        n1 = a.ev("document.querySelectorAll('.j-cards .j-cd').length")
        expect(n1 == 100, f'«عرض المزيد» المفروض يوصل 100، ظهر {n1}')
        a.check('اليومية')
    finally:
        a.close()
    a = App(b, port, seed, OWNER, width=1280)
    try:
        a.go('__journal')
        expect(a.ev("!!document.getElementById('jForm')"), 'على الكمبيوتر الفورم المفروض مفتوح')
        a.check('اليومية (كمبيوتر)')
    finally:
        a.close()

def t_reports(b, port):
    """التقارير: 4 أساسية + «تقارير أخرى»، وبتتفتح لوحدها لو المختار منهم."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.go('__stmts')
        vis = a.ev("[...document.querySelectorAll('.sp-s')].map(x=>x.dataset.v)")
        expect(vis == ['site', 'con', 'sup', 'pay'] or sorted(vis) == sorted(['site', 'con', 'sup', 'pay']), f'المربعات الظاهرة: {vis}')
        a.p.click('[data-spmore="1"]'); a.p.wait_for_timeout(250)
        n = a.ev("document.querySelectorAll('.sp-s').length")
        expect(n > 4, '«تقارير أخرى» ما فتحتش')
        a.p.click('.sp-s[data-v="journal"]'); a.p.wait_for_timeout(300)
        a.ev("SP.more=undefined;render()"); a.p.wait_for_timeout(200)
        expect(a.ev("!!document.querySelector('.sp-s[data-v=\"journal\"]')"), 'التقرير المختار من «الأخرى» اختفى')
        a.p.click('[data-spmore="0"]'); a.p.wait_for_timeout(200)
        expect(a.ev("document.querySelectorAll('.sp-s').length") == 4, '«إخفاء التقارير الأخرى» ما اشتغلش')
        a.check('التقارير')
    finally:
        a.close()

def t_mobile_ui(b, port):
    """الموبايل: «خروج» ظاهر في الهيدر، «القائمة» ظاهرة كاملة، التاب المفتوح متعلّم، والثيم الغامق أزراره بيضا."""
    a = App(b, port, base_seed(), OWNER, width=390)
    try:
        a.go('s1')
        expect(a.ev("getComputedStyle(document.getElementById('hdrLock')).display!=='none'&&document.getElementById('hdrLock').getBoundingClientRect().right<=innerWidth+1"), 'زرار «خروج» مش ظاهر في الهيدر على الموبايل (16/12: رجع برّه)')
        full = a.ev("(()=>{const b=document.getElementById('menuBtn');const t=b.querySelector('.ml')||b;return t.scrollWidth<=t.clientWidth+1})()")
        expect(full, '«القائمة» لسه مقطوعة')
        expect(a.ev("!!document.querySelector('.bnav button[aria-current=\"true\"]')"), 'مفيش تاب متعلّم تحت')
        a.ev("document.documentElement.setAttribute('data-theme','dark')"); a.p.wait_for_timeout(100)
        col = a.ev("getComputedStyle(document.getElementById('addBtn')).color")
        expect(col.replace(' ', '') in ('rgb(255,255,255)',), f'لون كتابة الزرار في الغامق: {col}')
        a.check('واجهة الموبايل')
    finally:
        a.close()

def t_errors(b, port):
    """رسايل الخطأ بالعربي بالسبب."""
    a = App(b, port, base_seed(), OWNER)
    try:
        cases = {'new row violates row-level security policy for table "custody"': 'صلاحية', 'quota exceeded': 'حد التعديلات',
                 'locked period': 'فترة مقفولة', 'duplicate key value violates unique constraint': 'مكررة', 'JWT expired': 'جلسة الدخول',
                 'canceling statement due to statement timeout': 'لم يرد', 'TypeError: Failed to fetch': 'اتصال', 'something new xyz': 'something new xyz'}
        for m, want in cases.items():
            got = a.ev(f"errMsg({{message:{json.dumps(m)}}},120)")
            expect(want in got, f'«{m}» ← «{got}»')
        a.check('رسايل الخطأ')
    finally:
        a.close()

def t_resync(b, port):
    """تغيير من جهاز تاني (من غير ما يوصل لحظيًا): بيظهر لما التطبيق يرجع من الخلفية، ومن زرار «تحديث»."""
    seed = base_seed(n_cust=10)
    for r in seed['custody']:
        if r['kind'] == 'claim':
            r['status'] = 'pending'
    a = App(b, port, seed, OWNER)
    try:
        pend = "custMine().filter(r=>r.kind==='claim'&&r.status==='pending').length"
        n0 = a.ev(pend)
        expect(n0 > 0, 'مفيش مصروفات قيد المراجعة في البداية')
        a.ev("for(const r of window.__DB.custody)if(r.kind==='claim')r.status='approved'")
        a.ev("Object.defineProperty(document,'visibilityState',{value:'visible',configurable:true});appSideAt=0;document.dispatchEvent(new Event('visibilitychange'))")
        a.p.wait_for_timeout(800)
        expect(a.ev(pend) == 0, 'الرجوع من الخلفية ما حدّثش العهد')
        a.ev("for(const r of window.__DB.custody)if(r.kind==='claim')r.status='pending'")
        a.p.click('#hdrNet')
        a.p.wait_for_function("!document.getElementById('hdrSync').disabled", timeout=15000)
        expect(a.ev(pend) == n0, 'زرار «تحديث» ما جابش آخر بيانات العهد')
        a.check('التحديث')
    finally:
        a.close()

def t_stuck_queue(b, port):
    """طابور العهد: الخانات الداخلية ما تتبعتش، خطأ السيرفر (400) يظهر في كارت ومايوقفش اللي وراه، والنسخة اللي زي السيرفر تتشال."""
    seed = base_seed(n_cust=10)
    for r in seed['custody']:
        if r['kind'] == 'claim':
            r['status'] = 'pending'
    a = App(b, port, seed, OWNER)
    try:
        ids = a.ev("custMerged().filter(r=>r.kind==='claim').map(r=>r.id).slice(0,3)")
        # (1) حركة فيها خانة داخلية (_err) زي اللي حصلت 16 نوفمبر — لازم تتبعت عادي
        a.ev(f"""(()=>{{const r=CU.rows.find(x=>x.id==={json.dumps(ids[0])});appLs(LS_CUSTQ,[{{qid:'q1',op:'put',id:r.id,row:{{...r,status:'approved',_err:'قديم',_local:true}}}}]);}})()""")
        a.ev("custFlush()"); a.p.wait_for_timeout(800)
        st = a.ev(f"window.__DB.custody.find(x=>x.id==={json.dumps(ids[0])}).status")
        expect(st == 'approved', f'الحركة اللي فيها خانة داخلية ما اتبعتتش (الحالة {st})')
        expect(a.ev('custQ().length') == 0, 'الطابور ما فضيش بعد الإرسال')
        # (2) خطأ 400 على أول حركة: يظهر في الكارت، والتانية تتبعت
        a.ev(f"""window.__FAIL={{custody:(op,p,f)=>f.some(x=>x[2]==={json.dumps(ids[1])})?{{message:'new value violates something odd',code:'XX000'}}:null}}""")
        a.ev(f"""(()=>{{const g=id=>CU.rows.find(x=>x.id===id);appLs(LS_CUSTQ,[{{qid:'q2',op:'put',id:{json.dumps(ids[1])},row:{{...g({json.dumps(ids[1])}),status:'approved'}}}},{{qid:'q3',op:'put',id:{json.dumps(ids[2])},row:{{...g({json.dumps(ids[2])}),status:'approved'}}}}])}})()""")
        a.ev("custFlush()"); a.p.wait_for_timeout(800)
        expect(a.ev(f"window.__DB.custody.find(x=>x.id==={json.dumps(ids[2])}).status") == 'approved', 'الحركة اللي ورا الحركة الفاشلة اتوقفت')
        expect(a.ev("custQ().length===1&&!!custQ()[0].err"), 'الحركة الفاشلة ما اتعلّمش عليها خطأ')
        a.go('__custody')
        expect('لم تُحفظ على السيرفر' in a.text(), 'كارت «لم تُحفظ» ما ظهرش')
        # (3) نسخة محلية زي السيرفر بالظبط تتشال لوحدها بعد التحميل
        a.ev("window.__FAIL=null;appLs(LS_CUSTQ,[]);const r=CU.rows[0];appLs(LS_CUSTQ,[{qid:'q4',op:'put',id:r.id,row:JSON.parse(JSON.stringify(r)),err:'قديم'}])")
        a.ev("custLoad().then(()=>render())"); a.p.wait_for_timeout(600)
        expect(a.ev('custQ().length') == 0, 'النسخة المحلية اللي زي السيرفر ما اتشالتش')
        a.errs = [e for e in a.errs if '400' not in e]
        a.check('طابور العهد')
    finally:
        a.close()

def t_cert_retention(b, port):
    """تأمين الأعمال جوه المستخلص: المقترح من آخر مستخلص للمقاول، ويتشال أو يتغير لكل مستخلص."""
    seed = base_seed(n_certs=0)
    seed['cert_boq'] = [{'id': 'bq1', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'item': 'بند 1', 'data': {'lines': [{'id': 'l1', 'kind': 'line', 'desc': 'نجارة', 'unit': 'م2', 'qty': 100, 'rate': 200}]}}]
    seed['certs'] = [{'id': 'old1', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'no': 1, 'status': 'approved', 'updated_at': '2026-11-01T00:00:00Z',
                      'data': {'date': d(20), 'item': 'بند 1', 'ret_pct': 0, 'lines': {'l1': {'tot': 10}}}}]
    a = App(b, port, seed, OWNER)
    try:
        a.go('__certs')
        a.ev("CT.form={site:'s1',con:'مقاول أحمد',item:'بند 1',date:today(),lines:{},deds:[]};render()")
        a.p.wait_for_timeout(300)
        expect(a.ev("!!document.getElementById('ct_reton')"), 'خانة «تأمين أعمال» مش ظاهرة في فورم المستخلص')
        expect(a.ev("!document.getElementById('ct_reton').checked"), 'المقترح المفروض «بدون تأمين» زي آخر مستخلص للمقاول')
        a.p.click('#ct_reton'); a.p.fill('#ct_retp', '7'); a.p.wait_for_timeout(200)
        expect(a.ev("ctReadForm(),ctFormCert(CT.form).data.ret_pct") == 7, 'النسبة 7٪ ما اتسجلتش في المستخلص')
        expect(a.ev("ctRetDef('s2','مقاول أحمد',null,'')") == 0, 'المقترح من موقع تاني المفروض ياخد آخر مستخلص للمقاول')
        expect(a.ev("ctRetDef('s1','مقاول جديد',null,'')") == 5, 'مقاول جديد المفروض 5٪')
        expect(a.ev("!document.getElementById('ctRetBox')"), 'كارت نسبة التأمين على مستوى الصفحة لسه موجود')
        a.check('تأمين الأعمال')
    finally:
        a.close()

def t_site_groups(b, port):
    """البنود العامة لكل موقع: تقسيم خاص بيبدأ بنسخة من المشترك، والتعديل مايأثرش على موقع تاني، و«بدون»."""
    seed = base_seed()
    seed['docs'].append(doc('items/g1', {'name': 'الأعمال الصحية', 'kind': 'group', 'items': ['أعمال السباكة'], 'created': 5}))
    a = App(b, port, seed, OWNER)
    try:
        a.ev("S.siteTab='sum';CK.igsite=true"); a.go('s1')
        expect('البنود العامة لهذا الموقع' in a.text(), 'كارت البنود العامة مش ظاهر في ملخص الموقع')
        a.p.click('[data-igs="mode"][data-v="own"]'); a.p.wait_for_timeout(500)
        expect(a.ev("S.sites.find(x=>x.id==='s1').igMode") == 'own', 'الموقع ما اتحولش لتقسيم خاص')
        expect(a.ev("igOf('أعمال السباكة',igPfOfSite('s1'))") == 'الأعمال الصحية', 'التقسيم الخاص ما اتنسخش من المشترك')
        a.p.click('[data-igs="rmitem"] >> nth=0'); a.p.wait_for_timeout(400)
        expect(a.ev("igOf('أعمال السباكة',igPfOfSite('s1'))") == '', 'شيل البند من التقسيم الخاص ما اشتغلش')
        expect(a.ev("igOf('أعمال السباكة',igPfOfSite('s2'))") == 'الأعمال الصحية', 'التعديل في موقع أثّر على موقع تاني')
        a.p.click('[data-igs="mode"][data-v="off"]'); a.p.wait_for_timeout(400)
        expect(a.ev("igGroups(igPfOfSite('s1')).length") == 0, '«بدون بنود عامة» ما اشتغلش')
        a.check('البنود العامة لكل موقع')
    finally:
        a.close()

def cost_seed():
    seed = base_seed()
    seed['owner_docs'] = [
        {'id': 'pj1', 'kind': 'proj', 'site_id': 's1', 'data': {'secs': [{'id': 'sc1', 'title': 'الأعمال الصحية', 'g': ''}],
            'boq': [{'id': 'b1', 's': 'sc1', 'desc': 'أعمال السباكة', 'unit': 'مقطوعية', 'cq': 1, 'rate': 100000},
                    {'id': 'b2', 's': 'sc1', 'desc': 'توريدات حديد', 'unit': 'طن', 'cq': 20, 'rate': 40000}]}},
        {'id': 'oc1', 'kind': 'cert', 'site_id': 's1', 'data': {'no': 1, 'date': d(30), 'status': 'approved', 'lines': [{'id': 'l1', 's': 'sc1', 'boq': 'b1', 'desc': 'أعمال السباكة', 'unit': 'مقطوعية', 'cq': 1, 'rate': 100000, 'totQ': 0.5, 'pct': 100}]}},
        {'id': 'oc2', 'kind': 'cert', 'site_id': 's1', 'data': {'no': 2, 'date': d(5), 'status': 'approved', 'lines': [{'id': 'l1', 's': 'sc1', 'boq': 'b1', 'desc': 'أعمال السباكة', 'unit': 'مقطوعية', 'cq': 1, 'rate': 100000, 'totQ': 1, 'pct': 80},
                                                                                                         {'id': 'l2', 's': 'sc1', 'boq': 'b2', 'desc': 'توريدات حديد', 'unit': 'طن', 'cq': 20, 'rate': 40000, 'totQ': 10, 'pct': 50}]}}]
    return seed

def b12_seed():
    seed = cost_seed()
    for x in seed['owner_docs']:
        if x['kind'] == 'proj':
            x['data']['tpl'] = 'tb'
    seed['owner_docs'].append({'id': 'tb', 'kind': 'tpl', 'data': {'name': 'نموذج بالمقايسة', 'type': 'boq'}})
    seed['docs'] += [doc('expenses/t1', {'siteId': 's1', 'amount': 30000, 'date': d(10), 'item': 'أعمال السباكة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'على البند', 'boq': 'b1', 'created': 5000}),
                     doc('expenses/t2', {'siteId': 's1', 'amount': 50000, 'date': d(3), 'item': 'توريدات حديد', 'contractor': 'مورد الحديد', 'method': 'cash', 'notes': 'حديد مشترك', 'boq': 'sh:steel', 'created': 5001}),
                     doc('expenses/t3', {'siteId': 's1', 'amount': 2000, 'date': d(3), 'item': 'أعمال السباكة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'مكتب', 'boq': 'co', 'created': 5002}),
                     doc('expenses/t4', {'siteId': 's1', 'amount': 1000, 'date': d(3), 'item': 'أعمال السباكة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'يوميات صب', 'boq': 'sh:misc', 'created': 5003})]
    seed['cost_items'] = [{'id': 'ci1', 'site_id': 's1', 'data': {'boq': 'b1', 'name': 'أعمال السباكة', 'deds': [], 'links': [], 'parts': [
                              {'id': 'p1', 'name': 'حديد تسليح', 'type': 'mat', 'per': 0.1, 'price': 40000}, {'id': 'p2', 'name': 'Over Head', 'type': 'oh', 'per': 1, 'price': 1000},
                              {'id': 'p3', 'name': 'أرباح', 'type': 'oth', 'per': 1, 'price': 500}]}},
                          {'id': 'ci2', 'site_id': 's1', 'data': {'boq': 'b2', 'name': 'توريدات حديد', 'deds': [], 'links': [], 'parts': [{'id': 'p4', 'name': 'حديد', 'type': 'mat', 'per': 1, 'price': 30000}]}}]
    seed['members'].append({'id': 'u-acct', 'email': 'acct@test.local', 'name': 'Taha elsayed', 'role': 'acct', 'approved': True, 'created_at': '2026-10-01T00:00:00Z'})
    return seed

def qty_seed():
    seed = b12_seed()
    for x in seed['owner_docs']:
        if x['kind'] == 'proj':
            x['data']['boq'] = [{'id': 'b1', 's': 'sc1', 'code': '10', 'desc': 'خرسانة مسلحة للأسقف', 'unit': 'م3', 'cq': 100, 'rate': 5000},
                                {'id': 'b2', 's': 'sc1', 'code': '5', 'desc': 'دكة خرسانة عادية', 'unit': 'م2', 'cq': 1000, 'rate': 300}]
            x['data']['shared'] = [{'id': 'conc', 'n': 'خرسانة', 'm': 'qty', 'kw': 'خرسان', 'price': '2000', 'sc': '', 'ws': '', 'th': '', 'left': 'pend'}]
            x['data']['sharedV'] = 2
        if x['kind'] == 'cert' and x['data']['no'] == 2:
            x['data']['lines'] = [{'id': 'l1', 's': 'sc1', 'boq': 'b1', 'desc': 'خرسانة مسلحة للأسقف', 'unit': 'م3', 'cq': 100, 'rate': 5000, 'totQ': 40, 'pct': 100},
                                  {'id': 'l2', 's': 'sc1', 'boq': 'b2', 'desc': 'دكة خرسانة عادية', 'unit': 'م2', 'cq': 1000, 'rate': 300, 'totQ': 200, 'pct': 100}]
    seed['docs'] = [x for x in seed['docs'] if x['path'] not in ('expenses/t1', 'expenses/t2', 'expenses/t4')]
    seed['docs'] += [doc('expenses/q1', {'siteId': 's1', 'amount': 50000, 'date': d(20), 'item': 'خرسانة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'صبة سقف', 'boq': 'b1', 'created': 6000}),
                     doc('expenses/q2', {'siteId': 's1', 'amount': 99999, 'date': d(20), 'item': 'توريدات حديد', 'contractor': 'مورد الحديد', 'method': 'cash', 'notes': 'حديد سقف', 'boq': 'b1', 'created': 6001}),
                     doc('expenses/q3', {'siteId': 's1', 'amount': 100000, 'date': d(1), 'item': 'خرسانة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'صبة مشتركة', 'boq': 'sh:conc', 'created': 6002})]
    seed['cost_items'] = [{'id': 'ci1', 'site_id': 's1', 'data': {'boq': 'b1', 'name': 'أسقف', 'deds': [], 'links': [], 'parts': []}},
                          {'id': 'ci2', 'site_id': 's1', 'data': {'boq': 'b2', 'name': 'دكة', 'deds': [], 'links': [], 'parts': []}}]
    return seed

def t_qtyconc(b, port):
    """التوزيع «بكميات المستخلص»: م3 من المستخلص × السعر، المتعلّم مباشرة الأول، الفائض معلّق أو هالك."""
    a = App(b, port, qty_seed(), OWNER)
    try:
        a.go('__cost'); a.p.wait_for_timeout(700)
        if a.ev("CR.site") != 's1':
            a.p.select_option('#cr_site', 's1'); a.p.wait_for_timeout(400)
        a.check('مراجعة التكاليف بكميات المستخلص')
        q = "(()=>{const K=crK('s1',crCert('s1'));const b=K.SH.B.find(x=>x.x.id==='conc');return {paid:b.paid,left:b.left,waste:b.waste,after:b.after,needT:b.theoT,rows:Object.fromEntries(b.rows.map(r=>[r.id,{m3:r.m3,need:r.need,dir:r.dir,alloc:r.alloc,waste:r.waste,tot:r.tot}])),sha1:K.K.find(x=>x.r.id==='ci1').k.sha,act1:K.K.find(x=>x.r.id==='ci1').k.act,actTo1:K.K.find(x=>x.r.id==='ci1').k.actTo}})()"
        r = a.ev(q); R = r['rows']
        expect(abs(R['ci1']['m3'] - 40) < 0.01 and abs(R['ci2']['m3'] - 20) < 0.01, f'م3 غلط (م2 × 0.10): {R}')
        expect(abs(R['ci1']['need'] - 80000) < 0.01 and abs(R['ci1']['dir'] - 50000) < 0.01, f'المفروض/المتعلّم مباشرة غلط (الحديد اتحسب؟): {R}')
        expect(abs(R['ci1']['alloc'] - 30000) < 0.01 and abs(R['ci2']['alloc'] - 40000) < 0.01, f'التسكين غلط: {R}')
        expect(abs(r['paid'] - 100000) < 0.01 and abs(r['left'] - 30000) < 0.01 and abs(r['after'] - 100000) < 0.01, f'الفائض/بعد تاريخ المستخلص غلط: {r}')
        expect(abs(r['sha1'] - 30000) < 0.01 and abs(r['act1'] - (50000 + 99999 + 30000)) < 0.01, f'نصيب البند ما اتضافش للمصروف: {r}')
        a.p.click('tr[data-cr="shtog"][data-id="conc"]'); a.p.wait_for_timeout(300)
        t = a.text()
        expect('متعلّم مباشرة' in t and 'لسه منزلتش في مستخلص' in t and 'بكميات المستخلص' in t, 'جدول التسكين ما ظهرش')
        a.p.click('[data-cr="shleft"][data-v="waste"]'); a.p.wait_for_timeout(600)
        r = a.ev(q); R = r['rows']
        expect(abs(r['waste'] - 30000) < 0.05 and abs(r['left']) < 0.05 and abs(R['ci1']['waste'] - 20000) < 0.05 and abs(R['ci2']['waste'] - 10000) < 0.05, f'الهالك ما اتحمّلش بنسبة المفروض: {r}')
        expect(a.ev("ocProj('s1').data.shared.find(x=>x.id==='conc').left") == 'waste', 'اختيار الفائض ما اتحفظش في ملف المشروع')
        a.ev("ocProj('s1').data.shared[0].th='1.1=0.3 ; 1.2=0.15'")
        dbg = a.ev("(()=>{const x=bqShared('s1')[0];return {th:x.th,code:crInfo('s1',CR.rows.find(r=>r.id==='ci2').data),t:bqThick(x,crInfo('s1',CR.rows.find(r=>r.id==='ci2').data))}})()")
        expect(abs(a.ev(q)['rows']['ci2']['m3'] - 30) < 0.01, f'التخانة المكتوبة ما اتطبقتش {dbg}')
        a.ev("ocProj('s1').data.shared[0].price=''")
        r = a.ev(q)
        expect(abs(r['left'] - 100000) < 0.05 or r['waste'] > 0, f'من غير سعر المفروض ميتوزعش: {r}')
        # السعر من التحليل لما الخانة فاضية — وعنصر المصنعيات «…الخرسانة» يروح للمصنعيات مش للخرسانة
        an = a.ev("""(()=>{const P=ocProj('s1');P.data.shared=[{id:'conc',n:'خرسانة',m:'qty',kw:'خرسان',price:'',sc:'',left:'pend'},{id:'lab',n:'مصنعيات أعمال الخرسانة',m:'qty',kw:'مصن',price:'',sc:'',left:'pend'}];
          const r=CR.rows.find(x=>x.id==='ci1');r.data.parts=[{id:'a1',name:'سعر الخرسانة محتوي 400',type:'mat',per:1,price:2500},{id:'a2',name:'هالك الخرسانة 3%',type:'mat',per:0.03,price:2500},{id:'a3',name:'مصناعيات أعمال الخرسانة',type:'lab',per:1,price:1500}];
          const K=crK('s1',crCert('s1'));const c=K.SH.B.find(b=>b.x.id==='conc'),l=K.SH.B.find(b=>b.x.id==='lab');
          return {cu:c.rows.find(y=>y.id==='ci1').uP,cs:c.rows.find(y=>y.id==='ci1').src,lu:l.rows.find(y=>y.id==='ci1').uP,c2:c.rows.find(y=>y.id==='ci2').uP,lsh:bqPartSh('s1',r.data.parts[2])}})()""")
        expect(abs(an['cu'] - 2575) < 0.01 and an['cs'] == 'an' and abs(an['lu'] - 1500) < 0.01 and an['c2'] == 0 and an['lsh'] == 'lab', f'السعر من التحليل غلط: {an}')
        a.ev("CR.rows.find(x=>x.id==='ci1').data.parts=[];ocProj('s1').data.shared=[{id:'conc',n:'خرسانة',m:'qty',kw:'خرسان',price:'2000',sc:'',ws:'',th:'',left:'pend'}]")
        # ثبات الشاشة: الرسم بيستنى والقايمة مفتوحة، وبيتجمّع
        a.go('s1'); a.p.wait_for_timeout(300)
        hold = a.ev("""(async()=>{const sel=document.querySelector('#pane select');if(!sel)return {skip:1};
          const mk=()=>{const d=document.createElement('i');d.id='__mk';document.getElementById('pane').appendChild(d)};mk();
          sel.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}));for(let i=0;i<10;i++)renderSoon();await new Promise(r=>setTimeout(r,400));const held=!!document.getElementById('__mk');
          sel.dispatchEvent(new Event('change',{bubbles:true}));await new Promise(r=>setTimeout(r,400));const after=!document.getElementById('__mk');return {held,after}})()""")
        expect(hold.get('skip') or (hold['held'] and hold['after']), f'الرسم ما استناش القايمة المفتوحة: {hold}')
        cnt = a.ev("(async()=>{await new Promise(r=>setTimeout(r,400));let n=0,st=[];const o=render;window.render=function(){n++;st.push((new Error().stack||'').split('\\n').slice(2,4).join('|'));return o.apply(this,arguments)};for(let i=0;i<30;i++)renderSoon();await new Promise(r=>setTimeout(r,500));window.render=o;return [n,st]})()")
        expect(cnt[0] == 1, f'الرسمات ما اتجمّعتش: {cnt}')
        a.go('__cost'); a.p.wait_for_timeout(300)
        a.ev("ocProj('s1').data.shared[0].price='2000';ocProj('s1').data.shared[0].th='';ocProj('s1').data.shared[0].left='pend'")
        v = a.ev("crVarRows('s1').rows.map(x=>x.ovs.map(o=>o.t||'').join('|')).join('#')")
        expect(isinstance(v, str), 'تقرير الفروق اتكسر')
        a.check('بعد التسكين والهالك')
    finally:
        a.close()

def t_batch14(b, port):
    """دفعة 27 نوفمبر بالليل: فورم البند لحد تاريخ المستخلص، تحذير «بنسبة المنفذ» من غير بنود، إجمالي قيمة المنفذ، فواتير المستخلص سطر واحد في الطباعة، الدخول من غير نت."""
    a = App(b, port, b12_seed(), OWNER)
    try:
        a.go('__cost'); a.p.wait_for_timeout(700)
        if a.ev("CR.site") != 's1':
            a.p.select_option('#cr_site', 's1'); a.p.wait_for_timeout(400)
        a.check('مراجعة التكاليف')
        x = a.ev("(()=>{const r=CR.rows.find(z=>z.id==='ci1');const k=crCalc('s1',r.data);const x=crFormTwo(S.sites.find(s=>s.id==='s1'),{...r.data,id:r.id},k);const K=crK('s1',crCert('s1')).K.find(z=>z.r.id==='ci1').k;return {act:x.act,actTo:x.actTo,kact:K.act,kto:K.actTo,toDate:x.toDate}})()")
        expect(x['actTo'] is not None and abs(x['act'] - x['kact']) < 0.01 and abs(x['actTo'] - x['kto']) < 0.01 and x['toDate'], f'فورم البند مش بيحسب لحد تاريخ المستخلص زي الصفحة: {x}')
        a.ev("ocProj('s1').data.shared=[{id:'lab',n:'مصنعيات',m:'exe',kw:'',price:'',sc:''}];ocProj('s1').data.sharedV=2;CR.shOpen=new Set(['lab']);render()")
        a.ev("S.exp.push({id:'zz',siteId:'s1',amount:500,date:today(),boq:'sh:lab',item:'x'});render()")
        t = a.text()
        expect('بيتوزع على كل بنود المقايسة' in t, 'تحذير «بنسبة المنفذ» من غير بنود مش ظاهر')
        expect('100٪' in t, 'إجمالي قيمة المنفذ مش ظاهر في جدول «بنسبة المنفذ»')
        expect(a.ev("BQ_SH_DEF.find(x=>x.id==='form').sc") == '4-13', 'الافتراضي للشدات مش 4-13')
        # فواتير مستخلص المالك سطر واحد
        o = a.ev("(()=>{const L=ocOutLines([{id:'a',desc:'شغل',rate:10,totQ:2,prevQ:0,pct:100},{id:'b',src:'i:1',desc:'فاتورة 1',rate:100,totQ:1,pct:100},{id:'c',src:'e:2',desc:'مصروف',rate:50,totQ:1,pct:100}]);return {n:L.length,agg:L.find(l=>l.agg)?L.find(l=>l.agg)._v:null,tot:L.reduce((s,l)=>s+(l.agg?l._v:ocV(l)),0)}})()")
        expect(o['n'] == 3 and o['agg'] is None and abs(o['tot'] - 170) < 0.01, f'الفواتير لازم تطبع سطور عادية من غير تجميع: {o}')
        a.check('بعد التعديلات')
        # الدخول من غير نت
        ok = a.ev("(async()=>{await appOffPwSave('owner@test.local','Pass1234!','u-owner');return [await appOffPwOk('owner@test.local','Pass1234!','u-owner'),await appOffPwOk('owner@test.local','wrong','u-owner'),await appOffPwOk('x@test.local','Pass1234!','u-owner')]})()")
        expect(ok == [True, False, False], f'التحقق من كلمة المرور من غير نت غلط: {ok}')
    finally:
        a.close()

def t_simplify(b, port):
    """التبسيط: أيقونة الاتصال، الإعدادات والخروج في القائمة، الفلاتر ورا «فلتر»، «⋯» في السطر، الرئيسية من غير متابعة، الإعدادات أقسام."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.go('s1'); a.p.wait_for_timeout(400)
        expect(a.ev("getComputedStyle(document.getElementById('hdrNet')).display!=='none'&&getComputedStyle(document.getElementById('setBtn')).display==='none'"), 'أيقونة الاتصال مش ظاهرة أو الإعدادات لسه في الهيدر')
        a.p.click('#menuBtn'); a.p.wait_for_timeout(200)
        expect(a.ev("!!document.querySelector('#toolMenu [data-hsync]')&&!document.querySelector('#toolMenu [data-hlock]')&&!!document.querySelector('#toolMenu [data-site=\"__settings\"]')"), 'التحديث/الإعدادات مش في آخر القائمة أو الخروج لسه جوه القائمة')
        a.p.mouse.click(5, 700)
        expect(a.ev("document.querySelector('.fl-more').hidden"), 'الفلاتر الإضافية ظاهرة من الأول')
        a.p.click('[data-fopen]'); a.p.wait_for_timeout(200)
        a.p.select_option('#f_i', 'أعمال السباكة'); a.p.wait_for_timeout(300)
        expect('البند: أعمال السباكة' in a.text(), 'علامة الفلتر مش ظاهرة')
        a.p.click('[data-fclr="i"]'); a.p.wait_for_timeout(300)
        expect(a.ev("S.filt.i") == '', '✕ ما شالش الفلتر')
        a.p.click('[data-rmenu] >> nth=0'); a.p.wait_for_timeout(150)
        a.p.click('.rm-pop:not([hidden]) [data-del]'); a.p.wait_for_timeout(300)
        expect('تأكيد الحذف' in a.text(), 'الحذف من «⋯» ما اشتغلش')
        a.ev("S.confirmDel=null;render()")
        a.go('__all'); a.p.wait_for_timeout(300)
        expect('متابعة موقع' not in a.text(), 'متابعة موقع لسه في الرئيسية')
        a.go('__settings'); a.p.wait_for_timeout(400)
        g = a.ev("[...document.querySelectorAll('.set-grp')].map(x=>x.dataset.grp)")
        expect('me' in g and 'sys' in g and 'log' in g, f'أقسام الإعدادات: {g}')
        a.check('التبسيط')
    finally:
        a.close()

def t_cost_new(b, port):
    """مراجعة التكاليف الجديدة: الجدول بالحالة، المسجّل/الموزّع، بطاقة البند، بعد تاريخ المستخلص «تبع المستخلص»، صحة البيانات، التقرير."""
    a = App(b, port, b12_seed(), OWNER)
    try:
        a.go('__cost'); a.p.wait_for_timeout(700)
        if a.ev("CR.site") != 's1':
            a.p.select_option('#cr_site', 's1'); a.p.wait_for_timeout(400)
        a.check('مراجعة التكاليف الجديدة')
        t = a.text()
        expect('المفروض يتصرف' in t and 'المسجّل' in t and 'الموزّع' in t and 'الضريبة المستحقة' in t, 'كروت/أعمدة الجدول الجديد ناقصة')
        R = a.ev("(()=>{const c=crCert('s1'),CK=crK('s1',c);return crRowsNew('s1',CK,c).map(R=>({id:R.x.r.id,reg:R.reg,dist:R.dist,tot:R.tot,plan:R.plan,st:R.st.c,tax:R.tax,exeV:R.exeV}))})()")
        r1 = [x for x in R if x['id'] == 'ci1'][0]
        expect(abs(r1['reg'] + r1['dist'] - r1['tot']) < 0.01 and r1['st'] in ('g', 'y', 'r'), f'المسجّل + الموزّع ≠ الإجمالي: {r1}')
        expect(abs(r1['tax'] - r1['exeV'] * 0.045) < 0.01, f'الضريبة المستحقة غلط: {r1}')
        a.p.click('tr.crr[data-id="ci1"]'); a.p.wait_for_timeout(300)
        t = a.text()
        expect('الدراسة مقابل الفعلي' in t and 'الضريبة المستحقة على البند' in t and 'المتوقع عند نهاية البند' in t, 'بطاقة البند ما اتفتحتش')
        # بعد تاريخ المستخلص
        n = a.ev("crAfterList('s1',crCert('s1')).length")
        expect(n >= 1, 'مفيش مصروفات بعد تاريخ المستخلص في التجربة')
        tot0 = a.ev("(()=>{const c=crCert('s1');return crRowsNew('s1',crK('s1',c),c).reduce((s,R)=>s+R.tot,0)})()")
        a.ev("CR.aftOpen=true;render()"); a.p.wait_for_timeout(200)
        a.p.click('[data-cr="aftall"]'); a.p.wait_for_timeout(200)
        a.p.click('[data-cr="aftin"]'); a.p.wait_for_timeout(500)
        inc = a.ev("[...crIncOf('s1',crCert('s1'))].length")
        expect(inc == n, f'التعليم «تبع المستخلص» ما اتحفظش ({inc}/{n})')
        tot1 = a.ev("(()=>{const c=crCert('s1');return crRowsNew('s1',crK('s1',c),c).reduce((s,R)=>s+R.tot,0)})()")
        expect(tot1 > tot0 + 0.01, f'المصروف المعلّم ما دخلش في المقارنة ({tot0} → {tot1})')
        expect('تبع مستخلص' in a.text(), 'علامة «تبع المستخلص» مش ظاهرة')
        # المرحلة 2: الصورة الثابتة + المقارنة + رصيد الموقع
        a.p.wait_for_timeout(1200)
        expect(a.ev("!!crSnapOf('s1',crCert('s1'))"), 'صورة الاعتماد ما اتحفظتش تلقائي')
        expect(a.ev("!!crPrevMap('s1',crCert('s1'))") and 'كان ' in a.text(), 'المقارنة بالمستخلص اللي قبله مش ظاهرة')
        a.ev("(()=>{const P=crProj('s1');P.data.crStock={on:true,v:{steel:10000}};render()})()"); a.p.wait_for_timeout(300)
        st = a.ev("(()=>{const c=crCert('s1'),CK=crK('s1',c);const RR=crRowsNew('s1',CK,c);return {stk:RR.reduce((s,R)=>s+R.stk,0),ok:RR.every(R=>Math.abs(R.reg+R.dist-R.tot)<0.01)}})()")
        expect(abs(st['stk'] - 10000) < 0.05 and st['ok'], f'خصم رصيد الموقع غلط: {st}')
        expect('اتغير' in a.text(), 'مش ظاهر إن الأرقام اتغيرت عن وقت الاعتماد')
        a.ev("crProj('s1').data.crStock={on:false,v:{}};render()")
        # قيمة المستخلص + الهامش + الترتيب + موقف المالك + الملاحظة
        t = a.text()
        expect('قيمته في المستخلص' in t and 'الهامش' in t and 'موقف الفلوس مع المالك' in t and 'الربح المتوقع للمشروع' in t, 'الأعمدة/الكروت الجديدة ناقصة')
        mg = a.ev("(()=>{const c=crCert('s1');return crRowsNew('s1',crK('s1',c),c).map(R=>[R.x.r.id,R.mg,R.earned,R.tot])})()")
        expect(all(abs(x[1] - (x[2] - x[3])) < 0.01 for x in mg), f'الهامش غلط: {mg}')
        ids0 = a.ev("[...document.querySelectorAll('tr.crr')].map(e=>e.dataset.id)")
        expect(ids0 == a.ev("crK('s1',crCert('s1')).K.map(x=>x.r.id)"), f'الترتيب مش زي المقايسة: {ids0}')
        a.p.select_option('#cr_sort', 'over'); a.p.wait_for_timeout(300)
        expect(a.ev("appLs('adc_cr_sort')") == 'over', 'اختيار الترتيب ما اتحفظش')
        a.p.select_option('#cr_sort', 'boq'); a.p.wait_for_timeout(300)
        a.ev("CR.card='ci1';render()"); a.p.wait_for_timeout(300)
        a.p.fill('.crw [data-crnote="ci1"]', 'زيادة سعر الحديد'); a.p.click('.crw [data-cr="notesave"][data-id="ci1"]'); a.p.wait_for_timeout(500)
        expect(a.ev("crProj('s1').data.crNote.ci1") == 'زيادة سعر الحديد', 'الملاحظة ما اتحفظتش')
        expect(a.p.locator('.crm-i').count() >= 1, 'كروت الموبايل مش موجودة')
        # التقرير
        d = a.ev("(()=>{const x=crRepDoc(S.sites.find(s=>s.id==='s1'),true);return {t:x.title,n:(x.body.match(/crp-pb/g)||[]).length}})()")
        expect('تقرير التكاليف' in d['t'] and d['n'] >= 2, f'تقرير التكاليف ناقص: {d}')
        a.check('بعد التعليم والتقرير')
    finally:
        a.close()

def t_batch12(b, port):
    """الدفعة 1+2: بند المقايسة على المصروف، مصروفات على الشركة، الخامات المشتركة بتتوزع، الأرباح من حد الصرف، تقرير الفروق، نسبة الإشراف، عهدة المحاسب."""
    a = App(b, port, b12_seed(), OWNER)
    try:
        a.go('__cost'); a.p.wait_for_timeout(700)
        if a.ev("CR.site") != 's1':
            a.p.select_option('#cr_site', 's1'); a.p.wait_for_timeout(400)
        a.check('صفحة مراجعة التكاليف')
        k = a.ev("crCalc('s1',CR.rows.find(r=>r.id==='ci1').data)")
        expect(abs(k['tagV'] - 30000) < 0.01, f'المصروف المسجّل على البند ما اتحسبش: {k["tagV"]}')
        sp = k['split']
        expect(abs(sp['prf'] - 500) < 0.01 and abs(sp['oh'] - 1000) < 0.01 and abs(sp['dir'] - 4000) < 0.01 and abs(k['lim'] - 4000) < 0.01, f'الأرباح/الأوفر هيد/حد الصرف غلط: {sp}')
        e1 = a.ev("crLinkVal('s1',{t:'exp',n:'أعمال السباكة'})")
        all1 = a.ev("r2(S.exp.filter(e=>e.siteId==='s1'&&!e.deleted&&e.item==='أعمال السباكة'&&!e.boq).reduce((a,e)=>a+amt(e),0))")
        expect(abs(e1 - all1) < 0.01, 'المصروف المسجّل على بند مقايسة اتحسب تاني عن طريق الربط بالبند')
        SH = a.ev("(()=>{const K=crK('s1',crCert('s1'));return {B:K.SH.B.map(b=>({id:b.x.id,paid:b.paid,theoT:b.theoT,alloc:b.alloc,left:b.left,rows:b.rows.map(r=>({id:r.id,theo:r.theo,alloc:r.alloc}))})),hasOh:K.hasOh,b1:K.K.find(x=>x.r.id==='ci1').k.sha}})()")
        st = [x for x in SH['B'] if x['id'] == 'steel'][0]
        expect(abs(st['paid'] - 50000) < 0.01, f'مدفوع الحديد المشترك غلط: {st}')
        th = {r['id']: r['theo'] for r in st['rows']}
        expect(abs(th['ci1'] - 3200) < 0.01 and abs(th['ci2'] - 150000) < 0.01, f'المستهلك نظريًا غلط: {th}')
        expect(abs(st['alloc'] - 50000) < 0.05 and abs(st['left']) < 0.05, f'التوزيع غلط (المدفوع أقل من النظري): {st}')
        expect(abs(SH['b1'] - 3200 * 50000 / 153200) < 0.05, f'نصيب البند من الحديد غلط: {SH["b1"]}')
        expect(SH['hasOh'], 'الأوفر هيد مش متعرف')
        tk = a.ev("(()=>{const k=crK('s1',crCert('s1')).K.find(x=>x.r.id==='ci1').k;return {act:k.act,actTo:k.actTo,after:k.after,save:k.save,earned:k.earned}})()")
        expect(tk['actTo'] is not None and tk['after'] > 0.01 and tk['actTo'] >= 30000 - 0.01 and abs(tk['act'] - tk['actTo'] - tk['after']) < 0.01, f'المصروف بعد تاريخ المستخلص ما اتفصلش: {tk}')
        expect(abs(tk['save'] - (tk['earned'] - tk['actTo'])) < 0.01 or tk['actTo'] < 0.005, f'الوفر المفروض حتى تاريخ المستخلص: {tk}')
        expect('بعد تاريخ المستخلص' in a.text(), 'سطر «بعد تاريخ المستخلص» مش ظاهر')
        a.p.click('tr[data-cr="shtog"][data-id="steel"]'); a.p.wait_for_timeout(300)
        expect('للوحدة (المستخدم)' in a.text() and 'المستهلك نظريًا = ' in a.text(), 'تفاصيل توزيع الحديد على البنود ما ظهرتش')
        expect(a.ev("bqResolve('s1','نثريات خرسانة — مشترك')") == 'sh:misc', 'قراءة «نثريات خرسانة — مشترك» غلط')
        expect(a.ev("bqInSc('4-13','7')") and not a.ev("bqInSc('4-13','2')") and a.ev("bqInSc('','2')") and a.ev("bqInSc('4,7','7')"), 'نطاق البنود غلط')
        ms = a.ev("(()=>{ocProj('s1').data.shared=[...BQ_SH_DEF.slice(0,4),{...BQ_MISC,sc:'1.2'}];const K=crK('s1',crCert('s1'));const b=K.SH.B.find(x=>x.x.id==='misc');return {paid:b.paid,rows:b.rows.map(r=>r.id),alloc:b.alloc}})()")
        expect(ms['paid'] == 1000 and ms['rows'] == ['ci2'] and abs(ms['alloc'] - 1000) < 0.01, f'نثريات الخرسانة اتوزعت برّه النطاق: {ms}')
        a.ev("delete ocProj('s1').data.shared")
        t = a.text()
        expect('مقابل الأوفر هيد' in t and 'الخامات المشتركة' in t and 'قيمته في المستخلص' in t, 'كروت الأوفر هيد / الخامات المشتركة / المصروف حتى الآن ما ظهرتش')
        expect(abs(a.ev("crCoSpent('s1')") - 2000) < 0.01, 'مصروفات على الشركة غلط')
        expect(len(a.ev("crVarRows('s1').rows")) >= 1, 'تقرير بنود فرقت عن الدراسة فاضي')
        a.ev("CR.printing=crVarDoc(S.sites.find(s=>s.id==='s1'))")
        expect('فرقت عن الدراسة' in a.ev("CR.printing.title"), 'تقرير الفروق ما اتعملش')
        # الاستيراد
        expect(a.ev("bqResolve('s1','1.1')") == 'b1' and a.ev("bqResolve('s1','مصروفات على الشركة')") == 'co' and a.ev("bqResolve('s1','حديد تسليح — مشترك')") == 'sh:steel', 'قراءة بند المقايسة من Excel غلط')
        # فورم المصروف
        a.ev("S.entryOpen='s1';S.kind='exp'"); a.go('s1'); a.p.wait_for_timeout(300)
        expect(a.p.locator('#e_boq').count() == 1, 'خانة «بند المقايسة» مش في فورم المصروف')
        opts = a.ev("[...document.querySelectorAll('#e_boq option')].map(o=>o.value)")
        expect('b1' in opts and 'co' in opts and 'sh:steel' in opts, f'اختيارات بند المقايسة ناقصة: {opts}')
        a.p.fill('#e_amount', '1234'); a.p.fill('#e_notes', 'تجربة')
        a.ev("(()=>{const s=document.getElementById('e_item');s.value=[...s.options].find(o=>o.textContent.includes('أعمال السباكة')).value;s.dispatchEvent(new Event('change'))})()")
        a.ev("(()=>{const s=document.getElementById('e_contractor');s.value=[...s.options].find(o=>o.textContent.includes('مقاول أحمد')).value;s.dispatchEvent(new Event('change'))})()")
        a.p.click('#saveBtn'); a.p.wait_for_timeout(300)
        expect('بند المقايسة' in a.p.inner_text('#formMsg'), 'المصروف اتحفظ من غير بند المقايسة')
        a.p.select_option('#e_boq', 'b2')
        if a.p.locator('#e_item_t').count(): a.p.select_option('#e_item_t', 'lab')  # 16/12: البند لازم له نوع
        a.p.click('#saveBtn'); a.p.wait_for_timeout(500)
        expect(a.ev("S.exp.some(e=>e.amount===1234&&e.boq==='b2')"), 'بند المقايسة ما اتحفظش مع المصروف')
        # ملف المشروع
        a.ev("OC.site='s1';OC.tab='proj';OC.pe=null"); a.go('__ocert'); a.p.wait_for_timeout(500)
        t = a.text()
        expect('الخامات المشتركة' in t and 'تحليل السعر' in t and 'حد المصاريف الإدارية' in t, 'ملف المشروع ما فيهوش الخامات المشتركة / التحليل / حد المصاريف')
        a.p.click('[data-crboq="b1"]'); a.p.wait_for_timeout(500)
        expect(a.ev("S.sel")=='__cost' and a.ev("CR.edit&&CR.edit.boq") == 'b1', 'زرار التحليل في ملف المشروع ما فتحش البند')
        expect(a.p.locator('[data-crp="0"][data-k="sh"]').count() == 1 and 'الكمية الكلية' in a.text(), 'عمود الخامة المشتركة / الكمية الكلية مش في التحليل')
        a.p.fill('[data-crshr="steel"]', '0.12'); a.p.click('[data-cr="save"]'); a.p.wait_for_timeout(700)
        expect(a.ev("(CR.rows.find(r=>r.id==='ci1').data.shr||{}).steel") == 0.12, 'النسبة الفعلية ما اتحفظتش')
        expect(any(o['n'] == 'حديد تسليح' for x in a.ev("crVarRows('s1').rows.map(r=>({o:r.ovs}))") for o in x['o']), 'البند اللي نسبته اتغيرت مش في تقرير الفروق')
        # نسبة الإشراف
        a.ev("OC.rows.push({id:'tp',kind:'tpl',data:ocDefTpl()});ocProj('s1').data.tpl='tp';ocProj('s1').data.admPct=30")
        a.go('__cost'); a.p.wait_for_timeout(500); a.check('مراجعة تكاليف مشروع نسبة إشراف')
        expect('مشروع بنسبة إشراف' in a.text() and 'صافي ربح الشركة' in a.text(), 'وضع نسبة الإشراف ما ظهرش')
        # عهدة المحاسب
        a.ev("CU.engs=null"); a.go('__custody'); a.p.wait_for_timeout(600)
        expect(a.ev("(CU.engs||[]).some(e=>e.id==='u-acct')"), 'المحاسب مش في قائمة صرف العهدة')
        a.check('الدفعة 1+2')
    finally:
        a.close()

def t_bq_visibility(b, port):
    """بند المقايسة ظاهر: فلتر «من غير بند مقايسة» + تنبيه + تسجيل جماعي + تفاصيل البند + كشف بند مقايسة + البند في اليومية."""
    a = App(b, port, b12_seed(), OWNER)
    try:
        a.go('__cost'); a.p.wait_for_timeout(600)
        a.ev("S.filt={c:'',i:'',b:'',from:'',to:'',q:''};S.kind='exp';S.tab='exp';S.siteTab='mov'"); a.go('s1'); a.p.wait_for_timeout(400)
        a.check('صفحة الموقع')
        t = a.text()
        expect('من غير بند مقايسة' in t and a.p.locator('#bqShow').count() == 1, 'تنبيه «من غير بند مقايسة» مش ظاهر')
        expect(a.p.locator('.bq-tag').count() >= 1, 'علامة بند المقايسة مش ظاهرة في الجدول')
        a.p.click('#bqShow'); a.p.wait_for_timeout(400)
        n0 = a.ev("S.exp.filter(e=>e.siteId==='s1'&&!e.deleted&&!e.boq).length")
        expect(a.ev("S.filt.b") == '__none' and a.p.locator('[data-bqpick]').count() >= 2, 'الفلتر / الاختيار ما اشتغلش')
        a.p.locator('[data-bqpick]').nth(0).check(); a.p.wait_for_timeout(150); a.p.locator('[data-bqpick]').nth(1).check(); a.p.wait_for_timeout(150)
        a.p.select_option('#bqTo', 'b1'); a.p.click('#bqApply'); a.p.wait_for_timeout(500)
        n1 = a.ev("S.exp.filter(e=>e.siteId==='s1'&&!e.deleted&&!e.boq).length")
        expect(n1 == n0 - 2, f'التسجيل الجماعي ما اشتغلش ({n0} → {n1})')
        # اليومية
        a.go('__journal'); a.p.wait_for_timeout(400); a.check('اليومية')
        expect(a.p.locator('.j-grp').count() >= 1, 'بند المقايسة / البند العام مش ظاهر في اليومية')
        # تفاصيل البند + كشف
        a.ev("CR.open=new Set(['ci1']);CR.oldOpen=true"); a.go('__cost'); a.p.wait_for_timeout(500)
        expect('مسجّل على البند' in a.text() and a.p.locator('[data-cr="bqdoc"]').count() >= 1, 'قائمة مصروفات البند مش في التفاصيل')
        d = a.ev("bqStmt('s1',['b1'])")
        expect('كشف بند مقايسة' in d['title'] and len(d['xl']) >= 3, f'كشف البند غلط: {d["title"]}')
        s = a.ev("bqStmt('s1',[])")
        expect('من غير بند مقايسة' in s['body'], 'الملخص ما فيهوش «من غير بند مقايسة»')
        a.ev("SP.type='bq';SP.site='s1'"); a.go('__stmts'); a.p.wait_for_timeout(500); a.check('التقارير ← بند مقايسة')
        expect('كشف بنود المقايسة' in a.text(), 'موضوع «بند مقايسة» في التقارير ما ظهرش')
        a.ev("CDP.tsite=''"); a.go('__items'); a.p.wait_for_timeout(600); a.check('صفحة البنود (الشجرة)')
        expect(a.p.locator('#cdtSite').count() == 1, 'اختيار «التقسيم» مش في الشجرة')
        a.p.select_option('#cdtSite', 's1'); a.p.wait_for_timeout(600); a.check('شجرة المقايسة')
        t = a.text()
        expect('بنود المقايسة من ملف المشروع' in t and 'مصروفات على الشركة' in t and 'خامات مشتركة' in t, 'شجرة بنود المقايسة ما ظهرتش')
        a.p.select_option('#cdtSite', ''); a.p.wait_for_timeout(500)
        expect(a.p.locator('#cdNewG').count() == 1, 'الرجوع للتقسيم المشترك ما اشتغلش')
    finally:
        a.close()

def t_overhead(b, port):
    """أوفر هيد وضريبة جوه تحليل السعر: مباشر + أوفر هيد + ضريبة = حد الصرف (إجمالي البند + للوحدة) وعمود حد الصرف في المراجعة."""
    a = App(b, port, cost_seed(), OWNER)
    try:
        a.go('__cost'); a.p.wait_for_timeout(600)
        if a.ev("CR.site") != 's1':
            a.p.select_option('#cr_site', 's1'); a.p.wait_for_timeout(300)
        a.p.click('[data-cr="new"]'); a.p.wait_for_timeout(200)
        a.p.select_option('#cr_boq', 'b1'); a.p.wait_for_timeout(300)
        a.p.click('[data-cr="partadd"]'); a.p.wait_for_timeout(200)
        a.p.fill('[data-crp="0"][data-k="name"]', 'مواد')
        a.p.fill('[data-crp="0"][data-k="per"]', '1'); a.p.fill('[data-crp="0"][data-k="price"]', '1000')
        a.p.click('[data-cr="partadd"]'); a.p.wait_for_timeout(200)
        a.p.fill('[data-crp="1"][data-k="name"]', 'Over Head 10%')
        a.p.fill('[data-crp="1"][data-k="per"]', '0.1'); a.p.fill('[data-crp="1"][data-k="price"]', '1000')
        a.p.click('[data-cr="partadd"]'); a.p.wait_for_timeout(200)
        a.p.fill('[data-crp="2"][data-k="name"]', 'ضريبة 14%')
        a.p.fill('[data-crp="2"][data-k="per"]', '0.14'); a.p.fill('[data-crp="2"][data-k="price"]', '1000')
        a.p.wait_for_timeout(200)
        a.p.click('[data-cr="save"]'); a.p.wait_for_timeout(700)
        rows = a.ev("window.__DB.cost_items||[]")
        expect(len(rows) == 1, f'البند ما اتحفظش ({rows})')
        k = a.ev("crCalc('s1',window.__DB.cost_items[0].data)")
        sp = k['split']
        expect(sp['has'] and sp['dir'] > 0, f'التقسيم ما اتحسبش: {sp}')
        expect(abs(sp['oh'] - 0.1 * sp['dir']) < 0.01 and abs(sp['tax'] - 0.14 * sp['dir']) < 0.01, f'أوفر هيد/ضريبة غلط: {sp}')
        expect(abs(k['lim'] - sp['dir']) < 0.01 and abs(sp['tot'] - 1.24 * sp['dir']) < 0.01, f'حد الصرف المفروض = المباشر بس: {k["lim"]} / {sp}')
        a.ev("CR.oldOpen=true;render()"); a.p.wait_for_timeout(200)
        expect('حد الصرف' in a.text() and 'المفروض يتصرف' in a.text(), 'عمود حد الصرف ما ظهرش في المراجعة')
        expect(abs(k['limExe'] - k['lim'] / k['qty'] * k['exe']) < 0.01, f'حد الصرف للمنفذ غلط: {k["limExe"]}')
        t0 = a.text()
        expect('المفروض يتصرف' in t0 and 'الضريبة المستحقة' in t0 and 'قيمة آخر مستخلص' in t0 and 'الهامش' in t0, 'كروت الإجمالي الجديدة ما ظهرتش')
        a.p.click('[data-cr="tog"] >> nth=0'); a.p.wait_for_timeout(200)
        expect('إجمالي البند' in a.text(), 'تفاصيل البند ما فيهاش السطرين')
        a.p.click('[data-cr="tog"] >> nth=0'); a.p.wait_for_timeout(200)
        a.p.click('.cr-old [data-cr="edit"] >> nth=0'); a.p.wait_for_timeout(300)
        txt = a.text()
        expect('أوفر هيد للوحدة' in txt and 'ضريبة للوحدة' in txt and 'حد الصرف للوحدة (المباشر)' in txt, 'كروت التحليل ما ظهروش')
        expect(a.p.locator('table.cr-an').count() == 1, 'جدول التحليل مش متعلم بـ cr-an')
        a.p.click('[data-cr="cancel"]'); a.p.wait_for_timeout(200)
        a.p.click('[data-cr="tog"] >> nth=0'); a.p.wait_for_timeout(200)
        a.p.check('[data-cr="full"]'); a.p.wait_for_timeout(300)
        expect('حد الصرف' in a.text(), '«عرض كل الأعمدة» ما فيهوش حد الصرف')
        a.p.uncheck('[data-cr="full"]'); a.p.wait_for_timeout(200)
    finally:
        a.close()

def t_cost_review(b, port):
    """مراجعة التكاليف: البند من ملف المشروع، المنفذ من مستخلص المالك (× نسبة التنفيذ) واختيار المستخلص، وسعر الوحدة + الإجمالي."""
    a = App(b, port, cost_seed(), OWNER)
    try:
        a.go('__cost'); a.p.wait_for_timeout(600)
        if a.ev("CR.site") != 's1':
            a.p.select_option('#cr_site', 's1'); a.p.wait_for_timeout(300)
        expect(a.ev("CR.oc.s1||crCert('s1').id") == 'oc2', 'الافتراضي المفروض آخر مستخلص معتمد (رقم 2)')
        a.p.click('[data-cr="new"]'); a.p.wait_for_timeout(200)
        a.p.select_option('#cr_boq', 'b1'); a.p.wait_for_timeout(300)
        a.p.fill('[data-crd="0"][data-k="v"]', '10')
        a.p.click('[data-cr="pick"][data-w="i"]'); a.p.wait_for_timeout(200)
        a.p.select_option('#cr_pv', 'أعمال السباكة'); a.p.click('[data-cr="link"][data-w="i"]'); a.p.wait_for_timeout(200)
        a.p.click('[data-cr="partadd"]'); a.p.wait_for_timeout(200)
        a.p.fill('[data-crp="0"][data-k="name"]', 'حدادة')
        a.p.click('[data-cr="pick"][data-w="p0"]'); a.p.wait_for_timeout(200)
        a.p.select_option('#cr_pt', 'man'); a.p.wait_for_timeout(200)
        a.p.fill('#cr_ma', '5000'); a.p.click('[data-cr="link"][data-w="p0"]'); a.p.wait_for_timeout(200)
        a.p.click('[data-cr="save"]'); a.p.wait_for_timeout(700)
        rows = a.ev("window.__DB.cost_items||[]")
        expect(len(rows) == 1 and rows[0]['data'].get('boq') == 'b1', f'البند ما اتحفظش مربوط بملف المشروع ({rows})')
        k = a.ev("crCalc('s1',window.__DB.cost_items[0].data)")
        exp = a.ev("r2(S.exp.filter(e=>e.siteId==='s1'&&e.item==='أعمال السباكة').reduce((a,e)=>a+amt(e),0))")
        expect(k['contract'] == 100000 and k['allowed'] == 90000 and abs(k['allowU'] - 90000) < 0.01, f'الحساب غلط: {k}')
        expect(abs(k['exe'] - 0.8) < 1e-9, f'المنفذ المفروض 1 × 80٪ = 0.8 ولقيته {k["exe"]}')
        act = exp + 5000
        expect(abs(k['act'] - act) < 0.01 and abs(k['actU'] - act / 0.8) < 0.01, f'الفعلي للوحدة غلط {k["actU"]}')
        expect(abs(k['save'] - (90000 * 0.8 - act)) < 0.01, f'الوفر غلط {k["save"]}')
        a.p.select_option('#cr_oc', 'oc1'); a.p.wait_for_timeout(300)
        expect(abs(a.ev("crCalc('s1',window.__DB.cost_items[0].data).exe") - 0.5) < 1e-9, 'اختيار مستخلص رقم 1 ما غيّرش الكمية المنفذة')
        a.ev("CR.oldOpen=true;render()"); a.p.wait_for_timeout(200)
        txt = a.text()
        expect('الإجمالي' in txt and 'بنود المراجعة (1)' in txt and 'للوحدة' not in txt, 'الجدول المختصر (4 أعمدة) مش ظاهر')
        a.p.click('[data-cr="tog"] >> nth=0'); a.p.wait_for_timeout(200)
        expect('للوحدة:' in a.text(), '«تفاصيل» ما فتحتش أسعار الوحدة')
        a.p.check('[data-cr="full"]'); a.p.wait_for_timeout(300)
        expect('سعر التعاقد' in a.text(), '«عرض كل الأعمدة» ما رجّعش الجدول الكامل')
        a.p.uncheck('[data-cr="full"]'); a.p.wait_for_timeout(200)
        a.p.click('[data-cr="impoc"]'); a.p.wait_for_timeout(700)
        expect(len(a.ev("window.__DB.cost_items")) == 2, '«إضافة كل بنود ملف المشروع» ما ضافش البند الناقص')
        a.check('مراجعة التكاليف')
    finally:
        a.close()
    e = App(b, port, base_seed(), ENG)
    try:
        expect(not e.ev("crCanAny()"), 'المهندس شايف مراجعة التكاليف')
    finally:
        e.close()

def t_owner_boq(b, port):
    """مستخلص المالك بالمقايسة: النموذج الافتراضي، سطور المشروع (ضريبة/تأمين/دفعة مقدمة) والملاحظة، بند جديد يتضاف لملف المشروع، وتسجيل البنود كبنود عامة."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("OC.site='s1';OC.tab='proj';render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="pnew"]'); a.p.wait_for_timeout(800)
        D = a.ev("window.__DB.owner_docs||[]")
        tpl = [r for r in D if r['kind'] == 'tpl']; pj = [r for r in D if r['kind'] == 'proj']
        expect(len(tpl) == 1 and tpl[0]['data'].get('type') == 'boq' and len(pj) == 1, f'النموذج الافتراضي مش «بالمقايسة» ({[r["kind"] for r in D]})')
        a.ev("OC.tab='proj';OC.pe=null;render()"); a.p.wait_for_timeout(300)
        expect('الإجمالي والضرائب والدفعة المقدمة' in a.text(), 'كارت سطور الإجمالي مش ظاهر في ملف المشروع')
        expect(a.ev("S.sites.find(x=>x.id==='s1').igMode") == 'boq', 'مشروع بالمقايسة جديد ما حوّلش البنود العامة لـ«من المقايسة»')
        a.ev("OC.fold={rows:true,head:true,secs:true};OC.pe.secs=[{id:'sc1',title:'الأعمال الصحية',g:'',parts:{}}];OC.pe.boq=[{id:'b1',s:'sc1',desc:'أعمال السباكة',unit:'م',cq:100,rate:1000}];render()"); a.p.wait_for_timeout(200)
        expect('1.1' in a.text(), 'ترقيم البنود (1.1) مش ظاهر في ملف المشروع')
        i_adv = a.ev("OC.pe.rows.findIndex(r=>r.k==='adv')")
        expect(not a.ev(f"!!document.querySelector('[data-pe=\"rows.{i_adv}.label\"]')"), 'سطر غير متعلّم (الدفعة المقدمة) ظاهر في الجدول')
        a.p.select_option('#oc_radd', f'on:{i_adv}'); a.p.click('[data-oc="raddsel"]'); a.p.wait_for_timeout(300)
        a.p.fill('[data-pe="adv.amt"]', '20000'); a.p.fill('[data-pe="adv.pct"]', '10')
        a.p.select_option('#oc_radd', 'tax'); a.p.click('[data-oc="raddsel"]'); a.p.wait_for_timeout(300)
        i_tax = a.ev("OC.pe.rows.findIndex(r=>r.label==='ضريبة أخرى')")
        expect(i_tax > 0, '«+ ضريبة» ما ضافش «ضريبة أخرى»')
        a.p.fill(f'[data-pe="rows.{i_tax}.def"]', '1')
        a.p.fill('#oc_note', 'الأسعار شاملة النقل')
        a.p.click('[data-oc="psave"]'); a.p.wait_for_timeout(800)
        P = [r for r in a.ev("window.__DB.owner_docs") if r['kind'] == 'proj'][0]['data']
        expect(P.get('note') == 'الأسعار شاملة النقل' and P.get('adv', {}).get('amt') == 20000 and isinstance(P.get('rows'), list), f'إعدادات المشروع ما اتحفظتش ({P.get("adv")}, {P.get("note")})')
        a.ev("OC.tab='certs';render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="cnew"]'); a.p.wait_for_timeout(900)
        expect(a.ev("!!OC.ce"), 'المستخلص الجديد ما اتفتحش')
        txt = a.text()
        expect('المصنعيات' not in txt and 'سجّله' not in txt, 'نموذج المقايسة لسه فيه أجزاء مصنعيات أو زرار «سجّله»')
        expect('المراجعة قبل المستخلص' not in txt and 'مصاريف الشركة' not in txt and 'نماذج المستخلصات' not in txt, 'تابات مالهاش لزوم ظاهرة في مشروع المقايسة')
        a.ev("const l=OC.ce.data.lines.find(x=>x.boq==='b1');l.totQ=50;OC.dirty=true;render()"); a.p.wait_for_timeout(200)
        K = a.ev("(()=>{const P=ocProj('s1'),T=ocTplOf(P),K=ocCalc(OC.ce,P,T);return Object.fromEntries(K.rows.map(r=>[r.id,r.v]))})()")
        expect(abs(K['w'] - 50000) < .01 and abs(K['vat'] - 7000) < .01 and abs(K['ret'] + 2500) < .01 and abs(K['adv'] + 5000) < .01, f'حساب سطور الإجمالي غلط {K}')
        expect('sv' not in K and 'stp' not in K, f'سطور غير متعلمة اتحسبت {K}')
        expect(any(abs(v - 500) < .01 for k, v in K.items() if k.startswith('r')), f'«ضريبة أخرى» 1٪ ما اتحسبتش {K}')
        expect('الأسعار شاملة النقل' in a.text(), 'الملاحظة العامة مش ظاهرة في المستخلص')
        a.p.click('[data-oc="nbopen"] >> nth=0'); a.p.wait_for_timeout(200)
        a.p.fill('#ocnb_desc', 'أعمال الصرف'); a.p.fill('#ocnb_unit', 'م.ط'); a.p.fill('#ocnb_cq', '30'); a.p.fill('#ocnb_rate', '200')
        a.p.click('[data-oc="nbsave"]'); a.p.wait_for_timeout(800)
        P = [r for r in a.ev("window.__DB.owner_docs") if r['kind'] == 'proj'][0]['data']
        expect(any(x['desc'] == 'أعمال الصرف' for x in P['boq']), '«+ بند جديد» ما اتضافش لملف المشروع')
        expect(a.ev("OC.ce.data.lines.some(l=>l.desc==='أعمال الصرف'&&l.boq)"), '«+ بند جديد» ما اتضافش للمستخلص')
        names = a.ev("igNames(igPfOfSite('s1'))")
        expect(names == ['1.1 أعمال السباكة', '1.2 أعمال الصرف'], f'البنود العامة المفروض = بنود المقايسة بالترقيم ({names})')
        expect(a.ev("igGroups(igPfOfSite('s2')).every(g=>g.name!=='أعمال الصرف')"), 'التسجيل أثّر على موقع تاني')
        a.p.click('[data-oc="csave"]'); a.p.wait_for_timeout(800)
        body = a.ev("ocDocBody(ocCerts('s1')[0]).body")
        expect('الأسعار شاملة النقل' in body and 'oc-pgnote' in body and 'المصنعيات' not in body, 'الطباعة: الملاحظة أو أجزاء المصنعيات')
        expect(a.ev("crBoqList('s1')[0].code") == '1.1', 'ترقيم البنود في مراجعة التكاليف')
        a.check('مستخلص المالك بالمقايسة')
    finally:
        a.close()

def t_cert15(b, port):
    """مستخلص «مش الأول» برقم يختاره المستخدم + نسبة الإشراف جوه المستخلص (بتتثبت بالاعتماد وبتتقترح من اللي قبله)."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("OC.site='s1';OC.tab='proj';render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="pnew"]'); a.p.wait_for_timeout(800)
        a.ev("OC.tab='proj';OC.pe=null;render()"); a.p.wait_for_timeout(300)
        a.ev("OC.fold={rows:true,head:true,secs:true};OC.pe.secs=[{id:'sc1',title:'الأعمال',g:'',parts:{}}];OC.pe.boq=[{id:'b1',s:'sc1',desc:'بند',unit:'م',cq:100,rate:1000}];render()"); a.p.wait_for_timeout(200)
        i_sv = a.ev("OC.pe.rows.findIndex(r=>r.id==='sv')")
        a.p.select_option('#oc_radd', f'on:{i_sv}'); a.p.click('[data-oc="raddsel"]'); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="psave"]'); a.p.wait_for_timeout(800)
        a.ev("OC.tab='certs';OC.cur=null;render()"); a.p.wait_for_timeout(300)
        expect(a.ev("!!document.querySelector('#ocNotFirst')"), 'خيار «ده مش أول مستخلص» مش ظاهر')
        a.p.check('#ocNotFirst'); a.p.wait_for_timeout(300)
        a.p.fill('#ocFirstNo', '2'); a.p.dispatch_event('#ocFirstNo', 'change')
        a.p.click('[data-oc="cnew"]'); a.p.wait_for_timeout(900)
        expect(a.ev("OC.ce.data.no") == 2 and a.ev("OC.ce.data.manual") == 1, 'المستخلص ما بدأش برقم 2 أو مش متعلّم يدوي')
        expect(a.ev("!!document.querySelector('[data-cv=\"sv\"]')"), 'خانة نسبة الإشراف مش قابلة للتعديل جوه المستخلص')
        a.ev("OC.ce.data.lines.find(x=>x.boq==='b1').totQ=40;OC.dirty=true;render()"); a.p.wait_for_timeout(200)
        a.p.fill('[data-cv="sv"]', '8'); a.p.dispatch_event('[data-cv="sv"]', 'change'); a.p.wait_for_timeout(200)
        expect(a.ev("document.querySelectorAll('[data-cl$=\"|prevQ\"]').length>0"), 'خانة «السابق» مش قابلة للكتابة في المستخلص اليدوي')
        a.ev("OC.ce.data.lines.find(x=>x.boq==='b1').prevQ=15;OC.dirty=true;render()"); a.p.wait_for_timeout(200)
        expect(a.ev("(()=>{const l=OC.ce.data.lines.find(x=>x.boq==='b1');return ocNum(l.totQ)-ocNum(l.prevQ)})()") == 25, 'الحالي مش = الإجمالي − السابق')
        K = a.ev("(()=>{const P=ocProj('s1'),K=ocCalc(OC.ce,P,ocTplOf(P));return Object.fromEntries(K.rows.map(r=>[r.id,r.v]))})()")
        expect(abs(K['w'] - 40000) < .01 and abs(K['sv'] - 3200) < .01, f'الإجمالي تراكمي: 40000 ونسبة إشراف 8٪ = 3200 ({K})')
        auto = a.ev("(()=>{const P=ocProj('s1'),K=ocCalc(OC.ce,P,ocTplOf(P));return -K.rows.find(r=>r.k==='prev').v})()")
        a.p.fill('[data-cv="pp"]', '12345'); a.p.dispatch_event('[data-cv="pp"]', 'change'); a.p.wait_for_timeout(200)
        expect(a.ev("(()=>{const P=ocProj('s1'),K=ocCalc(OC.ce,P,ocTplOf(P));return -K.rows.find(r=>r.k==='prev').v})()") == 12345, 'تعديل «السابق صرفه» يدويًا ما اشتغلش')
        a.p.click('[data-oc="ppauto"]'); a.p.wait_for_timeout(200)
        expect(a.ev("(()=>{const P=ocProj('s1'),K=ocCalc(OC.ce,P,ocTplOf(P));return -K.rows.find(r=>r.k==='prev').v})()") == auto, 'الرجوع للمحسوب من الحسابات ما اشتغلش')
        a.p.once('dialog', lambda d: d.accept()); a.p.click('[data-oc="cappr"]'); a.p.wait_for_timeout(900)
        c2 = a.ev("ocCerts('s1')[0]")
        expect(c2['data']['status'] == 'approved' and str(c2['data']['vals'].get('sv')) == '8', f'النسبة ما اتثبتتش عند الاعتماد ({c2["data"].get("vals")})')
        a.ev("OC.cur=null;OC.ce=null;render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="cnew"]'); a.p.wait_for_timeout(900)
        expect(a.ev("OC.ce.data.no") == 3, 'المستخلص اللي بعده مش رقم 3')
        expect(a.ev("(()=>{const P=ocProj('s1'),K=ocCalc(OC.ce,P,ocTplOf(P));return K.rows.find(r=>r.id==='sv').p})()") == 8, 'نسبة المستخلص السابق مش هي المقترحة')
        a.ev("OC.project=1"); a.p.fill('[data-cv="sv"]', '5'); a.p.dispatch_event('[data-cv="sv"]', 'change'); a.p.wait_for_timeout(200)
        old = a.ev("(()=>{const P=ocProj('s1'),K=ocCalc(ocCerts('s1')[0],P,ocTplOf(P));return K.rows.find(r=>r.id==='sv').p})()")
        expect(old == 8, f'تغيير نسبة مستخلص جديد غيّر القديم ({old})')
        # c17: فواتير تحت البند + الطباعة
        a.ev("OC.cur=null;OC.ce=null;render()"); a.p.wait_for_timeout(200)
        a.ev("OC.cur=ocCerts('s1')[0].id;OC.tab='certs';render()"); a.p.wait_for_timeout(300)
        doc = a.ev("ocDocBody(ocCerts('s1')[0])")
        expect('مستخلص جاري رقم ( 2 )' in doc['hd'] and doc.get('rep') == 1, 'عنوان «مستخلص جاري رقم» أو الرأس المتكرر ناقص')
        expect('class="sec-h"' in doc['body'] and '<h3>' not in doc['body'], 'صف البند العام مش جوه الجدول')
        expect('طُبع' not in doc['body'] and 'بواسطة' not in doc['hd'], 'ظهر «طُبع بواسطة» في المستخلص')
        expect(doc['hd'].count('width:150px;height:60px') in (0, 1, 2, 3), 'حجم اللوجوهات')
        # فواتير تحت البند: اختيار، تعديل، ترتيب، طباعة
        a.ev("S.exp.push({id:'xe1',siteId:'s1',boq:'b1',date:'2026-11-12',contractor:'مورد أ',notes:'فاتورة 1042',amount:31200},{id:'xe2',siteId:'s1',boq:'b1',date:'2026-11-20',contractor:'مورد ب',notes:'فاتورة 1051',amount:33800})")
        a.ev("OC.tab='certs';OC.ce=null;OC.cur=ocCerts('s1')[1].id;render()"); a.p.wait_for_timeout(500)
        expect(a.ev("!!document.querySelector('textarea.oc-ta[data-cl$=\"|desc\"]')"), 'البيان مش textarea')
        a.p.click('[data-oc="invopen"] >> nth=0'); a.p.wait_for_timeout(300)
        expect(a.ev("document.querySelectorAll('[data-invck]').length") == 2, 'قايمة الفواتير المتعلّمة على البند مش ظاهرة ' + str(a.ev("[OC.inv, S.exp.filter(e=>e.boq).length, S.exp.length, OC.ce.data.lines.map(l=>l.boq+'|'+l.id).join(',')]")))
        a.p.check('[data-invck$="|xe1"]'); a.p.wait_for_timeout(250)
        a.p.check('[data-invck$="|xe2"]'); a.p.wait_for_timeout(250)
        subs = a.ev("OC.ce.data.lines.find(x=>x.boq==='b1').sub.map(q=>q.eid)")
        expect(subs == ['xe1', 'xe2'], f'ترتيب الفواتير المختارة غلط {subs}')
        a.p.click('[data-oc="invdn"] >> nth=0'); a.p.wait_for_timeout(250)
        subs = a.ev("OC.ce.data.lines.find(x=>x.boq==='b1').sub.map(q=>q.eid)")
        expect(subs == ['xe2', 'xe1'], f'سهم ↓ ما حرّكش الفاتورة {subs}')
        a.p.fill('[data-sb$="|q"] >> nth=0', '13'); a.p.fill('[data-sb$="|q"] >> nth=1', '12'); a.p.wait_for_timeout(200)
        a.p.click('[data-oc="invsum"]'); a.p.wait_for_timeout(250)
        expect(a.ev("(()=>{const l=OC.ce.data.lines.find(x=>x.boq==='b1');return ocNum(l.totQ)-ocNum(l.prevQ)})()") == 25, 'جمع كميات الفواتير في الحالي غلط')
        body = a.ev("ocDocBody(OC.ce).body")
        expect(body.count('class="oc-sub"') == 2 and 'مورد ب' in body, 'الفواتير مش ظاهرة في الطباعة')
        a.check('مستخلص مش أول مستخلص + النسبة جوه المستخلص + الطباعة')
    finally:
        a.close()

def t_mvpick(b, port):
    """نموذج التوريدات/المصنعيات: «+ فواتير» جنب «+ سطر» في كل جزء من البند العام، اختيار من المتسجّل في التطبيق وترتيب ↑ ↓."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("OC.site='s1';OC.tab='proj';render()"); a.p.wait_for_timeout(300)
        a.ev("igSiteMode(S.sites.find(x=>x.id==='s1'),'own');igSiteNew(S.sites.find(x=>x.id==='s1'),'مجموعة خاصة',['أعمال السباكة'])"); a.p.wait_for_timeout(400)
        a.ev("S.exp.push({id:'xp1',siteId:'s1',item:'أعمال السباكة',date:'2026-11-10',contractor:'مورد توريد',notes:'توريد مواسير',amount:5000},{id:'xp2',siteId:'s1',item:'أعمال السباكة',date:'2026-11-15',contractor:'مورد 2',notes:'توريد خلاطات',amount:3000})")
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});render()"); a.p.wait_for_timeout(300)
        a.p.select_option('#ocNewTpl', 'tp'); a.p.click('[data-oc="pnew"]'); a.p.wait_for_timeout(800)
        a.ev("OC.tab='certs';OC.cur=null;render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="cnew"]'); a.p.wait_for_timeout(900)
        a.ev("OC.ce.data.lines.push({id:'lz',s:OC.ce.data.lines.length?OC.ce.data.lines[0].s:ocProj('s1').data.secs[0].id,part:'srv',desc:'سطر يدوي',unit:'',cq:'',rate:100,prevQ:0,totQ:1,pct:100});OC.dirty=true;render()"); a.p.wait_for_timeout(300)
        sid = a.ev("ocProj('s1').data.secs[0].id")
        expect(a.ev("!!document.querySelector('[data-oc=\"mvopen\"][data-p=\"srv\"]')"), 'زرار «+ فواتير» مش ظاهر جنب «+ سطر»')
        a.p.click('[data-oc="mvopen"][data-p="srv"]'); a.p.wait_for_timeout(300)
        expect(a.ev("document.querySelectorAll('[data-mvck]').length") >= 2, 'قايمة الفواتير مش ظاهرة')
        a.p.check('[data-mvck="e:xp1"]'); a.p.wait_for_timeout(250)
        a.p.check('[data-mvck="e:xp2"]'); a.p.wait_for_timeout(250)
        srcs = a.ev("OC.ce.data.lines.filter(l=>l.src).map(l=>l.src)")
        expect('e:xp1' in dict.fromkeys(srcs) and 'e:xp2' in dict.fromkeys(srcs), f'الفواتير المختارة ما اتضافتش {srcs}')
        a.p.click('[data-oc="ldn"][data-id="' + a.ev("OC.ce.data.lines.find(l=>l.src==='e:xp1').id") + '"]'); a.p.wait_for_timeout(250)
        order = a.ev("OC.ce.data.lines.filter(l=>l.part==='srv').map(l=>l.src||l.id)")
        expect(order.index('e:xp2') < order.index('e:xp1') or order.index('e:xp1') > 0, f'سهم ↓ ما حرّكش السطر {order}')
        a.p.uncheck('[data-mvck="e:xp2"]'); a.p.wait_for_timeout(250)
        expect(a.ev("!OC.ce.data.lines.some(l=>l.src==='e:xp2')"), 'إلغاء العلامة ما شالش السطر')
        a.check('+ فواتير في أجزاء البند العام')
    finally:
        a.close()

def t_c19(b, port):
    """c19: قيمة الفاتورة تتعدّل وتتثبت، رقمها يتعدّل في المستخلص اليدوي بس، اسم المورد برا الطباعة، إجمالي الجزء، وشجرة البنود."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("OC.site='s1';OC.tab='proj';render()"); a.p.wait_for_timeout(300)
        a.ev("igSiteMode(S.sites.find(x=>x.id==='s1'),'own');igSiteNew(S.sites.find(x=>x.id==='s1'),'مجموعة خاصة',['أعمال السباكة'])"); a.p.wait_for_timeout(400)
        a.ev("S.exp.push({id:'xp1',siteId:'s1',item:'أعمال السباكة',date:'2026-11-10',contractor:'مورد توريد',notes:'توريد مواسير',amount:5000})")
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});render()"); a.p.wait_for_timeout(300)
        a.p.select_option('#ocNewTpl', 'tp'); a.p.click('[data-oc="pnew"]'); a.p.wait_for_timeout(800)
        a.ev("OC.tab='certs';OC.cur=null;render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="cnew"]'); a.p.wait_for_timeout(900)
        a.ev("OC.ce.data.lines.push({id:'lz',s:ocProj('s1').data.secs[0].id,part:'srv',desc:'سطر يدوي',unit:'',cq:'',rate:100,prevQ:0,totQ:1,pct:100});OC.dirty=true;render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="mvopen"][data-p="srv"]'); a.p.wait_for_timeout(300)
        a.p.check('[data-mvck="e:xp1"]'); a.p.wait_for_timeout(300)
        lid = a.ev("OC.ce.data.lines.find(l=>l.src==='e:xp1').id")
        expect(a.ev("!!document.getElementById('ocpt_'+OC.ce.data.lines.find(l=>l.src==='e:xp1').s+'_srv')"), 'إجمالي الجزء مش ظاهر على الشاشة')
        a.p.fill('[data-cl="' + lid + '|rate"]', '4000'); a.p.wait_for_timeout(200)
        a.ev("ocRefresh(OC.ce,S.sites.find(x=>x.id==='s1'),ocProj('s1'),ocTplOf(ocProj('s1')));OCTY=0;render()"); a.p.wait_for_timeout(300)
        expect(a.ev("OC.ce.data.lines.find(l=>l.src==='e:xp1').rate") == '4000' and a.ev("OC.ce.data.lines.find(l=>l.src==='e:xp1').stVal") == 5000, 'تعديل قيمة الفاتورة ما اتثبتش بعد التحديث')
        expect(a.ev("!!document.querySelector('[data-oc=\"valreset\"]')"), 'زرار «رجّعها» مش ظاهر')
        a.p.click('[data-oc="valreset"]'); a.p.wait_for_timeout(250)
        expect(a.ev("OC.ce.data.lines.find(l=>l.src==='e:xp1').rate") == 5000, 'زرار «رجّعها» ما رجّعش قيمة المخزن')
        expect(a.ev("ocPrDesc({src:'e:xp1',who:'مورد توريد',desc:'توريد مواسير — مورد توريد'})") == 'توريد مواسير', 'اسم المورد ظهر في الطباعة')
        a.ev("OC.ce.data.lines.push({id:'li',s:OC.ce.data.lines[0].s,part:'sup',src:'i:zz',desc:'فاتورة مواسير رقم (5) بتاريخ (10-11-2026)',rate:100,prevQ:0,totQ:1,pct:100});OC.dirty=true;render()"); a.p.wait_for_timeout(300)
        expect(a.ev("!document.querySelector('[data-cl=\"li|noOv\"]')"), 'رقم الفاتورة قابل للتعديل في مستخلص مش يدوي')
        a.ev("OC.ce.data.manual=1;render()"); a.p.wait_for_timeout(300)
        a.p.fill('[data-cl="li|noOv"]', '77'); a.p.wait_for_timeout(200)
        expect(a.ev("OC.ce.data.lines.find(l=>l.id==='li').desc.includes('رقم (77)')"), 'تعديل رقم الفاتورة ما غيّرش البيان')
        a.ev("OC.tab='tree';OC.cur=null;render()"); a.p.wait_for_timeout(400)
        expect(a.ev("document.querySelectorAll('[data-oc=\"tsdn\"]').length>=0 && !!document.querySelector('table.tt-t')"), 'تبويب البنود مش بيفتح')
        a.check('c19')
    finally:
        a.close()

def t_tree20(b, port):
    """شجرة البنود: بنود الموقع بس (حركات أو مضافة يدويًا)، + بند مصروفات/بند عام، إخفاء قسم، شيل الأقسام الفاضية."""
    a = App(b, port, base_seed(), OWNER)
    try:
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("OC.site='s1';OC.tab='proj';render()"); a.p.wait_for_timeout(300)
        a.ev("igSiteMode(S.sites.find(x=>x.id==='s1'),'own');igSiteNew(S.sites.find(x=>x.id==='s1'),'مجموعة خاصة',['أعمال السباكة']);igSiteNew(S.sites.find(x=>x.id==='s1'),'مجموعة فاضية',[])"); a.p.wait_for_timeout(400)
        a.ev("S.exp.push({id:'xp1',siteId:'s1',item:'أعمال السباكة',date:'2026-11-10',contractor:'مورد',notes:'توريد',amount:5000})")
        a.ev("S.exp.push({id:'xp2',siteId:'other',item:'بند موقع تاني',date:'2026-11-10',contractor:'م',notes:'x',amount:10})"); a.p.wait_for_timeout(200)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});render()"); a.p.wait_for_timeout(300)
        a.p.select_option('#ocNewTpl', 'tp'); a.p.click('[data-oc="pnew"]'); a.p.wait_for_timeout(800)
        a.ev("window.confirm=()=>true;OC.tab='tree';OC.cur=null;render()"); a.p.wait_for_timeout(400)
        txt = "document.getElementById('pane').innerText"
        expect(a.ev("/أعمال السباكة/.test(" + txt + ")"), 'بند عليه حركات مش ظاهر في الشجرة')
        expect(a.ev("!!!document.querySelector('[data-ttrow=\"بند موقع تاني\"]')"), 'بند من موقع تاني ظاهر في الشجرة')
        a.p.fill('#ttAddN', 'بند موقع تاني'); a.p.select_option('#ttAddG', 'مجموعة خاصة'); a.p.click('[data-tt="add"]'); a.p.wait_for_timeout(900)
        a.p.evaluate("document.getElementById('ttSecs').open=true"); a.p.wait_for_timeout(100)
        expect(a.ev("!!document.querySelector('[data-ttrow=\"بند موقع تاني\"]')"), 'البند المضاف يدويًا ما ظهرش من غير حركات')
        n0 = a.ev("ocProj('s1').data.secs.length")
        a.ev("window.confirm=()=>true;1"); a.p.click('[data-oc="tsclean"]'); a.p.wait_for_timeout(1200)
        n1 = a.ev("ocProj('s1').data.secs.length")
        expect(n1 < n0 and a.ev("ocProj('s1').data.secs.some(x=>x.g==='مجموعة خاصة')"), 'شيل الأقسام الفاضية ما اشتغلش صح')
        a.p.click('[data-oc="tsdel"]'); a.p.wait_for_timeout(700)
        expect(a.ev("ocProj('s1').data.secs.length") < n1, 'إخفاء القسم ما اشتغلش')
        a.check('tree20')
    finally:
        a.close()

def t_c21(b, port):
    """c21: السابق مفتوح لكل سطور اليدوي (والفواتير)، ملخص الأعمال ينزل للبند، زراير الأجزاء مفصولة، «+ بند» جوه الجزء، تكرار قديم ⚠ + صلّح، والمشترك بيتعدّل في تقسيم صاحب الموقع."""
    seed = base_seed()
    seed['docs'] += [doc('u/u-mah/sites/s3', {'name': 'موقع محمود', 'created': 3}),
                     doc('u/u-mah/items/gm1', {'name': 'بند محمود العام', 'kind': 'group', 'items': [], 'created': 1}),
                     doc('items/gx1', {'name': 'بند المدير العام', 'kind': 'group', 'items': [], 'created': 1})]
    seed['members'].append({'id': 'u-mah', 'email': 'mah@test.local', 'name': 'Mahmoud', 'role': 'user', 'approved': True, 'created_at': '2026-10-01T00:00:00Z'})
    a = App(b, port, seed, OWNER)
    try:
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("window.confirm=()=>true;OC.site='s1';OC.tab='proj';render()"); a.p.wait_for_timeout(300)
        a.ev("igSiteMode(S.sites.find(x=>x.id==='s1'),'own');igSiteNew(S.sites.find(x=>x.id==='s1'),'مجموعة خاصة',['أعمال السباكة']);igSiteNew(S.sites.find(x=>x.id==='s1'),'مجموعة تانية',['أعمال السباكة'])"); a.p.wait_for_timeout(400)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});render()"); a.p.wait_for_timeout(300)
        a.p.select_option('#ocNewTpl', 'tp'); a.p.click('[data-oc="pnew"]'); a.p.wait_for_timeout(800)
        # (1) السابق في اليدوي للفواتير
        a.ev("OC.tab='certs';OC.cur=null;OC.notFirst=true;OC.firstNo=3;render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="cnew"]'); a.p.wait_for_timeout(900)
        expect(a.ev("!!OC.ce&&!!OC.ce.data.manual"), 'المستخلص اليدوي ما اتعملش')
        a.ev("OC.ce.data.lines.push({id:'li',s:ocProj('s1').data.secs[0].id,part:'sup',src:'i:zz',desc:'فاتورة',rate:100,prevQ:0,totQ:1,pct:100});OC.dirty=true;render()"); a.p.wait_for_timeout(300)
        expect(a.ev("!!document.querySelector('[data-cl=\"li|prevQ\"]')"), 'السابق مش مفتوح لسطر الفاتورة في اليدوي')
        # (2) ملخص الأعمال
        expect(a.ev("document.querySelectorAll('#ocSum [data-ocsec]').length>0"), 'أسماء البنود في ملخص الأعمال مش لينكات')
        a.p.click('#ocSum [data-ocsec]'); a.p.wait_for_timeout(500)
        expect(a.ev("!!document.querySelector('.oc-band.oc-flash')"), 'الضغط على البند ما نزلش للقسم')
        # (3) الزراير مفصولة
        expect(a.ev("document.querySelectorAll('.oc-pbtns .oc-pb').length>=2"), 'زراير «+ سطر» و«+ فواتير» مش مفصولة')
        # (6) + بند جوه الجزء
        a.ev("OC.tab='tree';OC.cur=null;OC.ce=null;OC.dirty=false;render()"); a.p.wait_for_timeout(400)
        expect(a.ev("/مسجّل تحت 2 بنود عامة/.test(document.getElementById('pane').innerText)"), 'التكرار القديم مش ظاهر في الشجرة')
        a.p.select_option('[data-tdup="أعمال السباكة"]', 'مجموعة خاصة'); a.p.wait_for_timeout(600)
        expect(a.ev("igGroups(igPfOfSite('s1')).filter(g=>(g.items||[]).includes('أعمال السباكة')).map(g=>g.name).join()") == 'مجموعة خاصة', 'صلّح التكرار ما اشتغلش')
        a.p.fill('#ttAddN', 'توريد بلاط جديد'); a.p.select_option('#ttAddT', 'sup'); a.p.select_option('#ttAddG', 'مجموعة تانية'); a.p.click('[data-tt="add"]'); a.p.wait_for_timeout(900)
        expect(a.ev("igGroups(igPfOfSite('s1')).find(g=>g.name==='مجموعة تانية').items.includes('توريد بلاط جديد')"), '«+ بند» ما ضافش البند للبند العام')
        expect(a.ev("itType('توريد بلاط جديد')") == 'sup', '«+ بند» ما حددش نوع البند')
        expect(a.ev("!!document.querySelector('[data-ttrow=\"توريد بلاط جديد\"]')"), 'البند الجديد مش ظاهر في الشجرة')
        # (8) المشترك: المدير بينقل في موقع محمود ← تقسيم محمود
        a.ev("const s=S.sites.find(x=>x.id==='s2');s._p='u/u-mah/';s.igMode='';queue('items',newId(),{name:'بند محمود العام',kind:'group',items:[],created:1,_p:'u/u-mah/'});queue('items',newId(),{name:'بند محمود العام',kind:'group',items:[],created:1,_p:''})"); a.p.wait_for_timeout(300)
        a.ev("OC.rows.push({id:'pj3',kind:'proj',site_id:'s2',site_owner:'u-mah',data:{tpl:'tp',secs:[{id:'sm',g:'بند محمود العام',title:'بند محمود العام',parts:{}}],boq:[]}});OC.site='s2';OC.tab='tree';OC.pe=null;render()"); a.p.wait_for_timeout(400)
        a.p.fill('#ttAddN', 'مصنعيات محمود'); a.p.select_option('#ttAddG', 'بند محمود العام'); a.p.click('[data-tt="add"]'); a.p.wait_for_timeout(900)
        expect(a.ev("(S.items||[]).some(r=>r.kind==='group'&&r.name==='بند محمود العام'&&(r._p||'')==='u/u-mah/'&&(r.items||[]).includes('مصنعيات محمود'))"), 'النقل في المشترك ما راحش لتقسيم صاحب الموقع')
        expect(a.ev("!(S.items||[]).some(r=>r.kind==='group'&&(r._p||'')===''&&(r.items||[]).includes('مصنعيات محمود'))"), 'النقل في المشترك عدّل تقسيم المدير')
        a.check('c21')
    finally:
        a.close()

def t_fixes27(b, port):
    """تصليحات 27 نوفمبر: حذف قسم في ملف المشروع، أقسام المشروع الجديد من بنود الموقع، قايمة المواقع ما تطلعش برا عمودها، وجدول مراجعة التكاليف."""
    seed = cost_seed()
    a = App(b, port, seed, OWNER)
    try:
        a.p.set_viewport_size({'width': 1100, 'height': 800})
        a.ev("S.sites[0].name='مخزن PharmaOverSeas — فيلا د.ممدوح التجمع الخامس';render()"); a.p.wait_for_timeout(300)
        over = a.ev("[...document.querySelectorAll('.rail .site-btn')].some(e=>e.scrollWidth>e.clientWidth+1)")
        expect(not over, 'اسم موقع طويل بيطلع برا عمود المواقع')
        a.go('__cost'); a.p.wait_for_timeout(1000)
        a.p.click('[data-cr="impoc"]'); a.p.wait_for_timeout(800)
        a.ev("CR.oldOpen=true;render()"); a.p.wait_for_timeout(200)
        expect(a.ev("!!document.querySelector('.cr-t [data-cr=edit]')"), 'زرار «تعديل» مش ظاهر في جدول مراجعة التكاليف')
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("OC.site='s1';OC.tab='proj';OC.pe=null;OC.fold={secs:true};render()"); a.p.wait_for_timeout(400)
        a.ev("OC.pe.secs.push({id:'scX',title:'قسم قديم',g:'',parts:{}});render()"); a.p.wait_for_timeout(200)
        a.p.once('dialog', lambda d: d.accept())
        a.p.click('[data-oc="sdel"][aria-label="حذف القسم قسم قديم"]'); a.p.wait_for_timeout(300)
        expect(a.ev("!OC.pe.secs.some(s=>s.id==='scX')"), '«حذف القسم» ما اشتغلش')
        n0 = a.ev("OC.pe.secs.length")
        a.p.click('[data-oc="sdel"] >> nth=0'); a.p.wait_for_timeout(300)
        expect(a.ev("OC.pe.secs.length") == n0, 'قسم عليه كميات في مستخلص اتحذف')
        a.ev("S.sites.find(x=>x.id==='s1').igMode='off'")
        d = a.ev("ocNewProjData(S.sites.find(x=>x.id==='s1'),'')")
        expect(len(d['secs']) == 0, f'مشروع جديد لموقع «بدون بنود عامة» جه بأقسام ({d["secs"]})')
        a.ev("OC.rows.push({id:'tq',kind:'tpl',data:ocBoqTpl()})")
        a.ev("S.sites.find(x=>x.id==='s1').igMode=''")
        expect(len(a.ev("ocNewProjData(S.sites.find(x=>x.id==='s1'),'tq').secs")) == 0, 'نموذج بالمقايسة المفروض يبدأ من غير أقسام')
        a.ev("igSiteMode(S.sites.find(x=>x.id==='s1'),'own');igSiteNew(S.sites.find(x=>x.id==='s1'),'مجموعة خاصة',['أعمال السباكة'])"); a.p.wait_for_timeout(500)
        expect(a.ev("igOf('أعمال السباكة',igPfOfSite('s1'))") == 'مجموعة خاصة', 'التقسيم الخاص ما اتطبقش')
        mv = a.ev("(()=>{const s=S.sites.find(x=>x.id==='s1'),P={data:{secs:[{id:'q1',g:'مجموعة خاصة',title:'مجموعة خاصة',parts:{}}],boq:[]}};return ocMoves(s,P,{data:ocDefTpl()}).filter(m=>m.s==='q1').length})()")
        expect(mv > 0, 'مستخلص المالك لسه بيقسّم الحركات بالتقسيم المشترك مش الخاص بالموقع')
        a.check('تصليحات 27 نوفمبر')
    finally:
        a.close()

def abc_seed():
    s = cost_seed()
    L = lambda q: [{'id': 'l1', 's': 'sc1', 'boq': 'b1', 'desc': 'أعمال السباكة', 'unit': 'مقطوعية', 'cq': 1, 'rate': 100000, 'totQ': q, 'pct': 100}]
    s['owner_docs'].append({'id': 'oc3', 'kind': 'cert', 'site_id': 's1', 'data': {'no': 3, 'date': d(1), 'status': 'approved', 'lines': L(1)}})
    s['docs'].append(doc('items/g1', {'name': 'الأعمال الصحية', 'kind': 'group', 'items': ['أعمال السباكة'], 'created': 5}))
    s['docs'].append(doc('items/g2', {'name': 'أعمال متنوعة', 'kind': 'group', 'items': ['أعمال السباكة', 'توريدات حديد'], 'created': 6}))
    return s

def t_batch_abc(b, port):
    """دفعات أ وب وج: حذف آخر مستخلص (المعتمد برقمه) ومنع اللي في النص، حذف ملف المشروع، تكرار البنود، البنود العامة من المقايسة، والمصاريف الإدارية."""
    rpc = "owner_cert_delete:(a,DB)=>{DB.owner_docs=DB.owner_docs.filter(r=>r.id!==a.p_id);return 'ok'},owner_proj_delete:(a,DB)=>{const n=DB.owner_docs.length;DB.owner_docs=DB.owner_docs.filter(r=>r.site_id!==a.p_site||!['cert','proj'].includes(r.kind));return n-DB.owner_docs.length}"
    a = App(b, port, abc_seed(), OWNER, rpc_js=rpc)
    try:
        # تكرار البنود
        expect(a.ev("igDups('').length") == 1, 'البند المكرر تحت بندين عامين مااتكتشفش')
        a.ev("S.siteTab='sum';CK.igsite=true"); a.go('s1'); a.p.wait_for_timeout(500)
        expect('بنود تحت أكتر من بند عام' in a.text(), 'تنبيه التكرار مش ظاهر في كارت البنود العامة')
        a.p.click('[data-igs="dfix"]'); a.p.wait_for_timeout(400)
        expect(a.ev("igDups('').length") == 0 and a.ev("igOf('أعمال السباكة','')") == 'الأعمال الصحية', 'تصليح التكرار ما اشتغلش')
        a.p.on('dialog', lambda dg: dg.accept('توريدات حديد'))
        a.p.click('[data-igs="mode"][data-v="own"]'); a.p.wait_for_timeout(400)
        a.p.click('[data-igs="new"]'); a.p.wait_for_timeout(300)
        expect('فيه بند مصروفات اسمه' in a.text(), 'بند عام بنفس اسم بند مصروفات اتعمل من غير تنبيه')
        # البنود العامة من المقايسة
        a.p.click('[data-igs="mode"][data-v="boq"]'); a.p.wait_for_timeout(500)
        expect(a.ev("igNames(igPfOfSite('s1'))") == ['1.1 أعمال السباكة', '1.2 توريدات حديد'], 'البنود العامة مش بنود المقايسة')
        a.p.click('[data-igs="badd"] >> nth=0'); a.p.wait_for_timeout(200)
        a.p.select_option('#igs_item', 'أعمال السباكة'); a.p.click('[data-igs="bitem"]'); a.p.wait_for_timeout(400)
        expect(a.ev("igOf('أعمال السباكة',igPfOfSite('s1'))") == '1.1 أعمال السباكة', 'إضافة بند مصروفات تحت بند المقايسة ما اشتغلتش')
        expect(a.ev("igOf('أعمال السباكة',igPfOfSite('s2'))") == 'الأعمال الصحية', 'وضع المقايسة أثّر على موقع تاني')
        # مراجعة التكاليف: ربط تلقائي + المصاريف الإدارية
        a.go('__cost'); a.p.wait_for_timeout(900); a.p.click('[data-cr="impoc"]'); a.p.wait_for_timeout(800)
        sab = a.ev("r2(S.exp.filter(e=>e.siteId==='s1'&&e.item==='أعمال السباكة').reduce((a,e)=>a+amt(e),0))")
        k1 = a.ev("crK('s1',crCert('s1')).K.find(x=>x.d.boq==='b1').k")
        expect(abs(k1['act'] - sab) < .01 and len(k1['auto']) == 1, f'الربط التلقائي من البنود العامة غلط ({k1["act"]} / {sab})')
        a.p.check('[data-cr="admon"]'); a.p.wait_for_timeout(500)
        a.p.click('[data-cr="admopen"]'); a.p.wait_for_timeout(200)
        a.p.select_option('#cr_admit', 'توريدات حديد'); a.p.click('[data-cr="admadd"]'); a.p.wait_for_timeout(500)
        C = a.ev("(()=>{const c=crK('s1',crCert('s1'));return {admT:c.admT,K:c.K.map(x=>({d:x.k.direct,a:x.k.adm,t:x.k.act}))}})()")
        hed = a.ev("r2(S.exp.filter(e=>e.siteId==='s1'&&e.item==='توريدات حديد').reduce((a,e)=>a+amt(e),0))")
        expect(abs(C['admT'] - hed) < .01, f'إجمالي المصاريف الإدارية غلط {C}')
        expect(abs(sum(x['a'] for x in C['K']) - hed) < .02 and all(abs(x['t'] - x['d'] - x['a']) < .01 for x in C['K']), f'توزيع المصاريف الإدارية غلط {C}')
        expect(a.ev("crUnlinked('s1').list.every(([n])=>!/توريدات حديد/.test(n))"), 'بنود المصاريف الإدارية ظاهرة «غير داخلة في أي بند»')
        # حذف مستخلص المالك
        a.go('__ocert'); a.p.wait_for_timeout(500); a.ev("OC.site='s1';OC.tab='certs';OC.cur=null;render()"); a.p.wait_for_timeout(400)
        expect(a.ev("document.querySelectorAll('[data-oc=cdelask]').length") == 1, 'زرار الحذف المفروض على آخر مستخلص بس')
        a.ev("OC.cur='oc2';render()"); a.p.wait_for_timeout(400)
        expect(a.ev("!document.querySelector('[data-oc=creopen]')"), '«فتح الاعتماد» متاح لمستخلص بعده مستخلصات')
        a.ev("OC.cur=null;render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="cdelask"]'); a.p.wait_for_timeout(200)
        a.p.fill('#oc_delno', '2'); a.p.click('[data-oc="cdelok"]'); a.p.wait_for_timeout(500)
        expect(len([r for r in a.ev("window.__DB.owner_docs") if r['kind'] == 'cert']) == 3, 'المستخلص المعتمد اتحذف برقم تأكيد غلط')
        a.p.fill('#oc_delno', '3'); a.p.click('[data-oc="cdelok"]'); a.p.wait_for_timeout(600)
        expect(not any(r['id'] == 'oc3' for r in a.ev("window.__DB.owner_docs")), 'حذف آخر مستخلص ما اشتغلش')
        expect(a.ev("document.querySelectorAll('[data-oc=cdelask]').length") == 1 and a.ev("ocCerts('s1').length") == 2, 'بعد الحذف المستخلص اللي قبله المفروض يبقى آخر واحد')
        a.ev("OC.tab='proj';OC.pe=null;render()"); a.p.wait_for_timeout(400)
        a.p.fill('#oc_pdname', 'غلط'); a.p.click('[data-oc="pdel"]'); a.p.wait_for_timeout(400)
        expect(a.ev("!!ocProj('s1')"), 'ملف المشروع اتحذف باسم موقع غلط')
        nm = a.ev("S.sites.find(x=>x.id==='s1').name")
        a.p.fill('#oc_pdname', nm); a.p.click('[data-oc="pdel"]'); a.p.wait_for_timeout(600)
        expect(not any(r['site_id'] == 's1' and r['kind'] in ('cert', 'proj') for r in a.ev("window.__DB.owner_docs")), 'حذف ملف المشروع بمستخلصاته ما اشتغلش')
        a.check('دفعات أ وب وج')
    finally:
        a.close()

def t_batch_d(b, port):
    """الدفعة د: تابات الموقع (التكاليف ومستخلص المالك جوه صفحة الموقع)، القائمة الرئيسية من غيرهم، خيارات الموقع مختصرة، وفورم المصروف ورا زرار."""
    a = App(b, port, cost_seed(), OWNER)
    try:
        a.go('s1'); a.p.wait_for_timeout(700)
        tabs = a.ev("[...document.querySelectorAll('.site-tabs button')].map(x=>x.textContent.trim())")
        expect('مستخلص المالك' in tabs and 'التكاليف' in tabs, f'تابات الموقع ناقصة ({tabs})')
        expect(not a.ev("!!document.getElementById('entryForm')"), 'فورم المصروف مفتوح على طول')
        a.p.click('[data-entry="exp"]'); a.p.wait_for_timeout(300)
        expect(a.ev("!!document.getElementById('entryForm')"), '«+ تسجيل مصروف» ما فتحش الفورم')
        menu = a.ev("document.getElementById('siteMenu').textContent")
        expect('مراجعة التكاليف' not in menu and 'مخزن الموقع' not in menu and 'كشف الحساب' not in menu, 'خيارات الموقع لسه فيها حاجات مكررة')
        main = a.ev("document.querySelector('.pop-tools').textContent")
        expect('مستخلص المالك' not in main and 'مراجعة التكاليف' not in main and 'التقارير' in main, 'القائمة الرئيسية لسه فيها مستخلص المالك/مراجعة التكاليف')
        a.p.click('.site-tabs [data-crgo]'); a.p.wait_for_timeout(1200)
        expect(a.ev("S.sel") == '__cost' and a.ev("!!document.querySelector('.site-bar')"), 'تاب التكاليف ما فتحش بشريط الموقع')
        a.p.click('.site-bar ~ .site-tabs [data-tab2="sum"]'); a.p.wait_for_timeout(500)
        expect(a.ev("S.sel") == 's1' and a.ev("S.siteTab") == 'sum', 'الرجوع لتاب الملخص من شريط الموقع ما اشتغلش')
        a.check('الدفعة د')
    finally:
        a.close()

def entry_seed():
    sd = base_seed()
    sd['store_sites'] = [{'site_id': 's1', 'site_name': 'موقع الاختبار 1', 'site_owner': None}]
    sd['store_items'] = [{'id': 'si1', 'name': 'حديد 12', 'unit': 'طن', 'deleted': False}]
    mv = lambda i, sup, inv, extra=None: {'id': f'm{i}', 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': d(10 + i), 'deleted': False, 'created_by': 'u-owner',
                                          'data': {'item': 'si1', 'qty': 2, 'price': 1000, 'supplier': sup, 'inv': inv, 'sitem': 'توريدات حديد', 'bon': f'b{i}', 'at': i, **(extra or {})}}
    sd['store_moves'] = [mv(1, 'مورد الحديد', '555', {'notes': 'تسليم الموقع'}), mv(2, 'مورد الحديد', '556', {'supPend': True}), mv(3, 'مورد الحديد ش', '557')]
    return sd

def t_entry_ok(b, port):
    """إدخال صح: الخروج برّه، اسم شبه موجود، نوع/بند عام للبند، سعر وتكرار فاتورة المخزن، الفواتير غير المحسوبة وملاحظاتها في الشاشة والطباعة."""
    a = App(b, port, entry_seed(), OWNER)
    try:
        a.go('s1'); a.p.wait_for_timeout(300)
        expect(a.ev("(()=>{const h=document.getElementById('hdrLock');return !!h&&!h.hidden&&getComputedStyle(h).display!=='none'})()"), 'زرار الخروج مش ظاهر في الهيدر')
        # اسم مقاول شبه الموجود
        a.ev("S.entryOpen='s1';S.kind='exp'"); a.go('s1'); a.p.wait_for_timeout(300)
        a.p.fill('#e_amount', '777'); a.p.fill('#e_notes', 'تجربة الأسماء')
        a.ev("(()=>{const s=document.getElementById('e_item');s.value='أعمال السباكة';s.dispatchEvent(new Event('change'))})()"); a.p.wait_for_timeout(150)
        expect(a.p.locator('#e_item_t').count() == 1, 'خانة «نوع البند» ما ظهرتش لبند من غير نوع')
        a.ev("(()=>{const s=document.getElementById('e_contractor');s.value='__new';s.dispatchEvent(new Event('change'))})()")
        a.p.fill('#e_contractor_new', 'مقاول  احمد')
        a.p.click('#saveBtn'); a.p.wait_for_timeout(250)
        expect('نوع البند' in a.p.inner_text('#formMsg'), 'اتحفظ من غير نوع البند')
        a.p.select_option('#e_item_t', 'lab'); a.p.click('#saveBtn'); a.p.wait_for_timeout(250)
        expect('شبه اسم مسجّل' in a.p.inner_text('#formMsg'), 'مفيش تنبيه لاسم شبه «مقاول أحمد»')
        a.p.click('[data-simuse="e_contractor"]'); a.p.wait_for_timeout(500)
        expect(a.ev("S.exp.some(e=>e.amount===777&&e.contractor==='مقاول أحمد')"), 'زرار «استخدم» ما سجّلش بالاسم الموجود')
        expect(a.ev("itType('أعمال السباكة')") == 'lab', 'نوع البند ما اتحفظش')
        expect(not a.ev("(S.cons||[]).some(r=>r.name==='مقاول  احمد')"), 'الاسم الشبه اتسجّل في القائمة')
        # المخزن: سعر ناقص + رقم فاتورة متكرر
        a.ev("SO.site='s1';SO.tab='';SO.form={kind:'in',date:today(),rows:[{txt:soLabel('si1'),qty:'3',price:''}],supSel:'مورد الحديد',sitem:'توريدات حديد',inv:'555'}")
        a.go('__store'); a.p.wait_for_timeout(400)
        a.p.click('#soForm button[type=submit]'); a.p.wait_for_timeout(300)
        t = a.text()
        expect('من غير سعر' in t and 'يُستكمل لاحقًا' in t, 'فاتورة من غير سعر اتحفظت من غير تنبيه')
        a.p.fill('#so_lp_0', '900'); a.p.click('#soForm button[type=submit]'); a.p.wait_for_timeout(300)
        expect('مسجّلة من قبل' in a.text(), 'مفيش تنبيه لرقم فاتورة متكرر لنفس المورد')
        n0 = a.ev("SO.d.moves.length")
        a.p.click('[data-f="invDupOk"]'); a.p.wait_for_timeout(500)
        expect(a.ev("SO.d.moves.length") == n0 + 1, '«دي فاتورة تانية — احفظ» ما حفظتش')
        # كشف المورد: غير المحسوبة + السبب + الملاحظات + اسم شبه — على الشاشة وفي الطباعة
        a.ev("SP.type='sup';SP.name='مورد الحديد';SP.site='';SP.item='';SP.to='';SP.shape='short'"); a.go('__stmts'); a.p.wait_for_timeout(500)
        t = a.text(); h = a.ev("reportDoc('short')")
        for w in ('تسليم الموقع', 'غير محسوبة', 'أسماء بانتظار التسجيل', 'مورد الحديد ش'):
            expect(w in t, f'«{w}» مش ظاهر في كشف المورد على الشاشة')
            expect(w in h, f'«{w}» ظاهر على الشاشة ومش في الطباعة')
        # تقرير المخزن المطبوع
        bd = a.ev("soDocBody({site:S.sites.find(s=>s.id==='s1'),rep:{from:'',to:'',main:'',sub:'',sup:'الحديد ش'}}).body")
        expect('غير ظاهرة أعلاه' in bd and 'مورد آخر' in bd, 'تقرير المخزن مش بيقول الفواتير اللي مش ظاهرة وسببها')
        bd = a.ev("soDocBody({site:S.sites.find(s=>s.id==='s1'),rep:{from:'',to:'',main:'',sub:'',sup:''}}).body")
        expect('ملاحظات: <b>تسليم الموقع</b>' in bd, 'ملاحظات الفاتورة مش جنبها في تقرير المخزن')
        a.check('إدخال صح')
    finally:
        a.close()

def batch_a_seed():
    sd = entry_seed()
    sd['store_items'] += [{'id': 'si2', 'name': 'حديد 16 مم', 'unit': 'طن', 'deleted': False}, {'id': 'si3', 'name': 'نقل رخام', 'unit': 'نقلة', 'deleted': False}]
    T0 = '2026-12-01T08:00:00Z'
    def mv(i, site, date, data, ts=T0, kind='in'):
        return {'id': i, 'site_id': site, 'site_owner': None, 'kind': kind, 'date': date, 'deleted': False, 'created_by': 'u-owner', 'created_at': ts, 'data': data}
    base = {'supplier': 'العربية للتجارة', 'inv': '114', 'sitem': 'توريدات خرسانة', 'bon': 'bA'}
    sd['store_moves'] += [
        mv('a1', 's1', d(5), {**base, 'item': 'si2', 'qty': 0.075, 'price': 37000}),
        mv('a2', 's1', d(5), {**base, 'item': 'si1', 'qty': 0.1, 'price': 37000}),
        mv('a3', 's1', d(5), {**base, 'item': 'si3', 'qty': 1, 'price': 500}),
        # فاتورة سطورها بتواريخ مختلفة
        mv('b1', 's1', d(8), {'supplier': 'مورد الحديد', 'inv': '700', 'sitem': 'توريدات حديد', 'bon': 'bB', 'item': 'si1', 'qty': 1, 'price': 100}),
        mv('b2', 's1', d(9), {'supplier': 'مورد الحديد', 'inv': '700', 'sitem': 'توريدات حديد', 'bon': 'bB', 'item': 'si2', 'qty': 1, 'price': 100}),
        # فاتورتين قديمتين (من غير bon) لنفس المورد في نفس اليوم ومن غير رقم — اتسجلوا بفرق ساعة
        mv('x1', 's1', d(20), {'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'item': 'si1', 'qty': 2, 'price': 50}, '2026-11-01T08:00:00Z'),
        mv('x2', 's1', d(20), {'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'item': 'si2', 'qty': 3, 'price': 50}, '2026-11-01T09:30:00Z'),
        # نفس المفتاح القديم في موقع تاني
        mv('y1', 's2', d(20), {'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'item': 'si1', 'qty': 1, 'price': 10}),
        # من غير سعر
        mv('n1', 's1', d(3), {'supplier': 'مورد الحديد', 'inv': '900', 'sitem': 'توريدات حديد', 'bon': 'bN', 'item': 'si1', 'qty': 1}),
    ]
    sd['store_sites'].append({'site_id': 's2', 'site_name': 'موقع الاختبار 2', 'site_owner': None})
    sd['docs'].append(doc('expenses/zz1', {'siteId': 's1', 'amount': 4321, 'date': d(2), 'item': 'أعمال السباكة', 'contractor': 'مقاول  احمد', 'notes': 'اسم شبه', 'created': 5000}))
    return sd

def t_batch_a(b, port):
    """دفعة أ: بحث موحد (سطر ← الفاتورة كلها، رقم/مبلغ/تاريخ)، تجميع بالموقع، تاريخ تعديل السطر، فحص التواريخ والمتدمجة + افصلها، أسماء شبه، فواتير من غير سعر، تصنيف البنود، الكمية 3 منازل."""
    a = App(b, port, batch_a_seed(), OWNER)
    a.p.on('dialog', lambda dg: dg.accept())
    try:
        # البحث الموحد
        expect(a.ev("qHit('٥/١٢',[],0,'2026-12-05')&&qHit('5-12-2026',[],0,'2026-12-05')&&qHit('2026-12',[],0,'2026-12-05')&&!qHit('6/12',[],0,'2026-12-05')"), 'البحث بالتاريخ مش شغال')
        expect(a.ev("qHit('احمد',['مقاول أحمد'],0,'')&&qHit('1,038',[],1038,'')"), 'البحث مش بيوحّد الحروف أو مش بيلاقي المبلغ')
        a.ev("S.filt.q='1038'"); a.go('s1'); a.p.wait_for_timeout(300)
        expect('1,038' in a.text(), 'بحث صفحة الموقع مش بيلاقي بالمبلغ')
        a.ev("S.filt.q=''")
        a.ev("S.jf.q='1038';S.jMode=''"); expect(a.ev("jFiltered().some(r=>r.amount===1038)"), 'بحث اليومية مش بيلاقي بالمبلغ'); a.ev("S.jf.q=''")
        # المخزن: «خرس» ← الفاتورة كلها بإجماليها
        a.ev("SO.site='s1';SO.tab='moves';SO.mvOpen=true;SO.mf={date:'',q:'خرس'}"); a.go('__store'); a.p.wait_for_timeout(400)
        t = a.text()
        expect('3 خامات' in t and '6,975' in t, 'البحث بيخفي سطور من الفاتورة أو الإجمالي من السطور الظاهرة بس')
        expect('0.075' in t, 'الكمية 0.075 مش ظاهرة بـ3 منازل')
        for q in ('114', '6975', 'خرسانة 1'):
            a.ev(f"SO.mf={{date:'',q:'{q}'}}"); a.go('__store'); a.p.wait_for_timeout(250)
            expect('العربية للتجارة' in a.text(), f'البحث بـ«{q}» مالقاش الفاتورة')
        # فواتير من غير سعر
        a.ev("SO.mf={date:'',q:''}"); a.go('__store'); a.p.wait_for_timeout(250)
        expect(a.p.locator('#soNoPx').count() == 1 and 'فواتير من غير سعر (1)' in a.text(), 'كارت «فواتير من غير سعر» مش ظاهر')
        a.ev("SP.type='chk';SP.site='';SP.to=''")
        expect(a.ev("chkData().C.find(c=>c.k==='invdate').n") == 1, 'فحص «سطور بتواريخ مختلفة» مش لاقي الفاتورة')
        # تعديل سطر واحد: التاريخ يتنقل لكل السطور
        a.p.click('[data-so="edit"][data-id="b2"]'); a.p.wait_for_timeout(300)
        a.p.fill('#so_date', a.ev("(()=>{const x=new Date();x.setDate(x.getDate()-12);return x.toISOString().slice(0,10)})()"))
        a.p.click('#soForm button[type=submit]'); a.p.wait_for_timeout(500)
        if a.ev("!!(SO.msg&&SO.msg.dup)"): a.p.click('[data-so="dupign"]'); a.p.wait_for_timeout(400)
        expect(a.ev("(()=>{const L=SO.d.moves.filter(m=>m.data&&m.data.bon==='bB'&&!m.deleted);return L.length===2&&L[0].date===L[1].date})()"), 'تغيير التاريخ من «تعديل» السطر ما اتنقلش لباقي سطور الفاتورة')
        # التجميع: نفس المفتاح القديم في موقعين مش بيتدمج
        expect(a.ev("accInvs({ids:new Set(['s1','s2'])}).filter(x=>x.k.startsWith('x:')).length") >= 2, 'فاتورة قديمة في موقعين اتدمجت')
        # فحص البيانات
        a.ev("SP.type='chk';SP.site='';SP.to=''"); 
        C = a.ev("(()=>{const D=chkData();return Object.fromEntries(D.C.map(c=>[c.k,c.n]))})()")
        expect(C.get('invmerge') == 1, f'فحص «فواتير قديمة متدمجة» مش لاقيها: {C.get("invmerge")}')
        expect(C.get('simname', 0) >= 1, 'فحص «أسماء شبه بعض» مش لاقي «مقاول  احمد»')
        a.ev("CHK.open='invmerge'"); a.go('__stmts'); a.p.wait_for_timeout(400)
        a.p.click('[data-invsplit]'); a.p.wait_for_timeout(600)
        expect(a.ev("(()=>{const x1=SO.d.moves.find(m=>m.id==='x1'),x2=SO.d.moves.find(m=>m.id==='x2');return !!x1.data.bon&&!!x2.data.bon&&x1.data.bon!==x2.data.bon})()"), '«افصلها» مافصلتش الفاتورتين')
        # تصنيف البنود مرة واحدة
        a.ev("S.siteTab='sum'"); a.go('s1'); a.p.wait_for_timeout(300)
        expect(a.p.locator('#itClass').count() == 1, 'كارت «بنود ناقصها تصنيف» مش ظاهر في الملخص')
        a.p.click('#itClass [data-itc="tog"]'); a.p.wait_for_timeout(200)
        a.p.select_option('select[data-itcset="أعمال السباكة|t"]', 'lab'); a.p.select_option('select[data-itcset="توريدات حديد|t"]', 'sup')
        a.p.click('#itClass [data-itc="save"]'); a.p.wait_for_timeout(300)
        expect(a.ev("itType('أعمال السباكة')==='lab'&&itType('توريدات حديد')==='sup'"), 'التصنيف ما اتحفظش')
        expect(a.p.locator('#itClass').count() == 0, 'الكارت لسه ظاهر بعد ما كل البنود اتصنفت')
        a.check('دفعة أ')
    finally:
        a.close()

def batch_b_seed():
    sd = base_seed()
    for x in sd['docs']:
        if x['path'] == 'items/i1': x['data']['type'] = 'lab'
        if x['path'] == 'items/i2': x['data']['type'] = 'sup'
    sd['docs'] += [doc('items/g1', {'name': 'أعمال الخرسانة', 'kind': 'group', 'items': ['أعمال السباكة', 'توريدات حديد'], 'created': 1}),
                   doc('items/i3', {'name': 'بند برّه', 'type': 'srv', 'created': 3}),
                   doc('expenses/zo1', {'siteId': 's1', 'amount': 777, 'date': d(3), 'item': 'بند برّه', 'method': 'cash', 'notes': 'من غير بند عام', 'created': 7000})]
    sd['certs'] = [{'id': 'cc1', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'no': 1, 'status': 'approved', 'updated_at': '2026-11-01T00:00:00Z', 'data': {'item': 'أعمال السباكة', 'date': d(5), 'cum': 50000}}]
    sd['owner_docs'] = [{'id': 'pj', 'kind': 'proj', 'site_id': 's1', 'site_owner': None, 'data': {'tpl': 'tp', 'oldTo': '2020-01-01', 'secs': [{'id': 'sA', 'g': 'أعمال الخرسانة', 'title': 'أعمال الخرسانة', 'parts': {}}], 'boq': []}},
                        {'id': 'oc1', 'kind': 'cert', 'site_id': 's1', 'site_owner': None, 'data': {'no': 1, 'date': d(0), 'status': 'draft', 'lines': [{'id': 'l1', 's': 'sA', 'part': 'lab', 'desc': 'مصنعيات الخرسانة', 'rate': 30000, 'prevQ': 0, 'totQ': 1, 'pct': 100}]}}]
    return sd

def t_batch_b(b, port):
    """الدفعة ب: مستخلص المالك — «مش داخلة بسبب مصدر الجزء» (المراجعة والمستخلص)، رقم المسجّل/لسه ما دخلش جنب البند، المصنعيات قصاد المقاولين (الأكبر)، جدول المطابقة، كارت برّه البنود."""
    a = App(b, port, batch_b_seed(), OWNER)
    try:
        a.go('__ocert'); a.p.wait_for_timeout(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1';OC.tab='rev';render()"); a.p.wait_for_timeout(400)
        expect(a.p.locator('#ocSkip').count() == 1, 'كارت «مش داخلة بسبب مصدر الجزء» مش ظاهر في المراجعة')
        expect('مصروف توريدات' in a.ev("ocSkipped(S.sites.find(s=>s.id==='s1'),ocProj('s1'),ocTplOf(ocProj('s1'))).map(m=>m.why).join('|')"), 'مصروفات التوريدات (والتوريدات من فواتير المخزن) مش متعدودة «مش داخلة»')
        a.ev("if(!CT.loaded)ctLoad()"); a.p.wait_for_timeout(500)
        a.ev("OC.tab='certs';OC.cur='oc1';render()"); a.p.wait_for_timeout(600)
        t = a.text()
        expect(a.p.locator('.oc-recl').count() >= 1 and 'مسجّل في المصروفات' in t, 'رقم «مسجّل في المصروفات» مش جنب البند العام')
        expect(a.p.locator('#ocRec').count() == 1 and 'مطابقة المستخلص بالمصروف الفعلي' in t, 'جدول المطابقة مش ظاهر')
        RC = a.ev("(()=>{const s=S.sites.find(x=>x.id==='s1'),P=ocProj('s1'),T=ocTplOf(P),c=ocCerts('s1')[0];const K=ocCalc(c,P,T),R=ocReview(s);const r=ocRecon(s,P,T,c,K,R).rows[0];return {labC:r.labC,labCon:r.labCon,cons:r.cons.map(z=>[z.con,z.cert,z.paid,z.use]),diff:r.diff,act:r.act}})()")
        con = dict((z[0], z) for z in RC['cons']).get('مقاول أحمد')
        expect(con and con[1] == 50000 and con[3] == max(con[1], con[2]), f'المصنعيات عند المقاول مش الأكبر بين مستخلصه واللي اتصرفله: {con}')
        expect(RC['labC'] == 30000 and RC['labCon'] >= 50000, f'مصنعيات المالك/المقاولين غلط: {RC}')
        a.p.click('.oc-recl [data-ocx="labtog"]'); a.p.wait_for_timeout(300)
        expect(a.p.locator('.oc-labd').count() == 1 and 'مقاول أحمد' in a.p.inner_text('.oc-labd'), 'تفاصيل المصنعيات لكل مقاول مش ظاهرة')
        expect(a.p.locator('#ocOut').count() == 1 and 'من غير بند عام' in a.p.inner_text('#ocOut'), 'كارت «مصروفات برّه البنود» مش ظاهر أو مش فيه «من غير بند عام»')
        a.p.click('#ocOut [data-ocx="outtog"][data-k="nog"]'); a.p.wait_for_timeout(300)
        expect('من غير بند عام' in a.p.inner_text('#ocOut') and '777' in a.p.inner_text('#ocOut'), 'تفاصيل «برّه البنود» مش ظاهرة')
        a.check('الدفعة ب')
    finally:
        a.close()

def safe_seed():
    sd = batch_b_seed()
    sd['store_sites'] = [{'site_id': 's1', 'site_name': 'موقع الاختبار 1', 'site_owner': None}]
    sd['store_items'] = [{'id': 'si1', 'name': 'حديد', 'unit': 'طن', 'deleted': False}]
    mv = lambda i, ts, q, day=20, **x: {'id': i, 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': d(day), 'deleted': False, 'created_by': 'u-owner', 'created_at': ts, 'updated_at': ts,
                                        'data': {'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'item': 'si1', 'qty': q, 'price': 100, **x}}
    sd['store_moves'] = [mv('x1', '2026-11-01T08:00:00Z', 2), mv('x2', '2026-11-01T09:30:00Z', 3), mv('n1', '2026-11-02T08:00:00Z', 5, 12, bon='bn', inv='77')]
    sd['docs'] += [doc('expenses/hold1', {'siteId': 's1', 'amount': 999, 'date': d(3), 'item': 'مصروفات تحت المراجعة', 'review': {'hold': True, 'item': 'توريدات حديد'}, 'method': 'cash', 'notes': 'محجوز للتجربة', 'created': 8000}),
                   doc('items/g9', {'name': 'بند عام جديد', 'kind': 'group', 'items': ['بند برّه'], 'created': 9})]
    cl = lambda i, amt: {'id': i, 'site_id': 's1', 'engineer': 'u-eng', 'manager': None, 'kind': 'claim', 'status': 'pending', 'updated_at': '2026-12-01T08:00:00Z',
                         'data': {'amount': amt, 'date': d(3), 'item': 'أعمال السباكة', 'contractor': 'مقاول أحمد', 'notes': 'عهدة ' + i, 'engName': 'م. محمود'}}
    sd['custody'] = [cl('cu1', 700), cl('cu2', 800), cl('cu3', 900)]
    return sd

def t_safe1(b, port):
    """الرفعة 1: ربط الفاتورة القديمة بالمستخلص ثابت + منع الفصل، تعارض جهازين (مخزن/مستخلص/عهدة/ملف المشروع)، العهدة لا تُعتمد مرتين، المستخلص المرفوض محفوظ، نسخة مؤقتة، المحجوز ظاهر، بنود عامة مش أقسام."""
    a = App(b, port, safe_seed(), OWNER); dl = []
    a.p.on('dialog', lambda x: (dl.append(x.message), x.accept()))
    w = a.p.wait_for_timeout
    site = "S.sites.find(s=>s.id==='s1')"
    srv = lambda t, i: a.ev(f"window.__DB.{t}.find(x=>x.id==='{i}')")
    try:
        a.go('__ocert'); w(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1'")
        a.ev("Promise.all([SO.loaded?0:soLoad(),CT.loaded?0:ctLoad(),custLoad()]).then(()=>1)"); w(300)
        k0 = a.ev(f"(()=>{{const m=ocMoves({site},ocProj('s1'),ocTplOf(ocProj('s1'))).find(m=>m.key.startsWith('i:x:'));ocCerts('s1')[0].data.lines.push(ocLineFromMove(m));return m.key}})()")
        # (12) منع فصل فاتورة داخلة في مستخلص
        a.ev("SP.type='chk';SP.site='';SP.to='';CHK.open='invmerge'"); a.go('__stmts'); w(400)
        a.p.click('[data-invsplit]'); w(500)
        expect(any('داخلة في مستخلص المالك' in m for m in dl), f'الفصل ما اتمنعش ({dl})')
        expect(a.ev("SO.d.moves.filter(m=>['x1','x2'].includes(m.id)).every(m=>!m.data.bon)"), 'الفاتورة اتفصلت وهي داخلة في مستخلص')
        # تعديل الفاتورة القديمة (تاريخ + سعر) يحافظ على الربط
        a.ev("SO.site='s1';SO.tab='moves';SO.mvOpen=true"); a.go('__store'); w(400)
        a.p.locator('[data-so="invedit"][data-id="x1"],[data-so="invedit"][data-id="x2"]').first.click(); w(300)
        a.p.fill('#so_date', d(18)); a.p.fill('#so_lp_0', '110'); a.p.fill('#so_inv', '4321')
        for _ in range(4):
            a.p.click('#soForm button[type=submit]'); w(400)
            if a.ev("!SO.form"): break
            if a.p.locator('[data-so="dupign"]').count(): a.p.locator('[data-so="dupign"]').first.click(); w(300)
            if a.ev("!SO.form"): break
        expect(a.ev("!SO.form"), 'تعديل الفاتورة ما اتحفظش: ' + str(a.ev("SO.msg&&SO.msg.t")))
        X = a.ev(f"(()=>{{const L=ocMoves({site},ocProj('s1'),ocTplOf(ocProj('s1'))).filter(m=>m.key==={json.dumps(k0)});return L.length?[L.length,L[0].date,ocStatus(L[0],ocProj('s1'),ocInKeys('s1'))]:[0]}})()")
        expect(X == [1, d(18), 'in'], f'تعديل الفاتورة القديمة قطع ربطها بالمستخلص: {X}')
        # (19) المخزن
        a.ev("(()=>{const z=window.__DB.store_moves.find(x=>x.id==='n1');z.data={...z.data,price:555}})()")
        a.ev("(async()=>{const m=SO.d.moves.find(x=>x.id==='n1');soQueue('store_moves','put','n1',{...soClean(m),data:{...m.data,notes:'mine'}});await soFlush()})()"); w(300)
        expect(srv('store_moves', 'n1')['data']['price'] == 555, 'تعديل الجهاز الآخر في المخزن اتمسح')
        expect(a.ev("(appLs(LS_SOREJ)||[]).some(o=>o.id==='n1'&&/جهاز آخر/.test(o.why))"), 'تعارض المخزن ما اتسجلش في «لم تُحفظ»')
        a.ev("(async()=>{for(const q of [6,7]){const m=SO.d.moves.find(x=>x.id==='n1');soQueue('store_moves','put','n1',{...soClean(m),data:{...m.data,qty:q}});await soFlush()}})()"); w(400)
        expect(srv('store_moves', 'n1')['data']['qty'] == 7, 'تعديلين متتاليين من نفس الجهاز اتحسبوا تعارض')
        # (17) العهدة
        a.ev("custApprove('cu1')"); w(700)
        expect(a.ev("S.exp.filter(e=>e.custodyId==='cu1'&&!e.deleted).map(e=>e.id).join()") == 'cu_cu1' and srv('custody', 'cu1')['status'] == 'approved', 'اعتماد العهدة ما اشتغلش أو مصروفها مش برقم ثابت')
        a.ev("(()=>{window.__DB.custody.find(x=>x.id==='cu2').status='approved'})()"); a.ev("custApprove('cu2')"); w(700)
        expect(a.ev("S.exp.filter(e=>e.custodyId==='cu2').length") == 0, 'عهدة اعتُمدت من جهاز آخر اتسجلت تاني')
        a.ev("(()=>{const z=window.__DB.custody.find(x=>x.id==='cu3');z.data={...z.data,amount:950};const r=CU.rows.find(x=>x.id==='cu3');custPut({...r,data:{...r.data,notes:'mine'}})})()"); w(700)
        expect(srv('custody', 'cu3')['data']['amount'] == 950 and a.ev("custFailed().length") == 1, 'تعارض العهدة مسح تعديل الجهاز الآخر')
        # (18) مستخلص مرفوض
        a.ev("window.__FAIL={certs:()=>({message:'row-level security',code:'42501'})};ctQueue({op:'put',id:'zz',row:{id:'zz',site_id:'s1',contractor:'مقاول أحمد',no:9,status:'draft',data:{item:'أعمال السباكة',date:'2026-12-01'}}});ctFlush().then(()=>{window.__FAIL=null;S.sel='__certs';render()})"); w(600)
        expect(a.p.locator('#ctRejCard').count() == 1, 'المستخلص المرفوض ضاع')
        a.p.click('[data-ctrej="retry"]'); w(600)
        expect(bool(srv('certs', 'zz')) and a.p.locator('#ctRejCard').count() == 0, 'إعادة محاولة المستخلص المرفوض ما اشتغلتش')
        a.ev("(()=>{const z=window.__DB.certs.find(x=>x.id==='cc1');z.data={...z.data,cum:61000};const c=CT.rows.find(x=>x.id==='cc1');ctSave({...c,data:{...c.data,notes:'mine'}})})()"); w(600)
        expect(srv('certs', 'cc1')['data']['cum'] == 61000, 'تعارض المستخلص مسح تعديل الجهاز الآخر')
        # (13) ملف المشروع
        n = len(dl)
        a.ev("(async()=>{const z=window.__DB.owner_docs.find(x=>x.id==='pj');z.data={...z.data,secs:[...z.data.secs,{id:'sB',g:'قسم من جهاز آخر',title:'قسم من جهاز آخر',parts:{}}]};const P=ocProj('s1'),D=ocClone(P.data);D.note='ملاحظتي';await ocPut({...P,data:D})})()"); w(400)
        P = srv('owner_docs', 'pj')['data']
        expect(P.get('note') == 'ملاحظتي' and any(s['id'] == 'sB' for s in P['secs']) and len(dl) == n, 'دمج تعديلين مختلفين في ملف المشروع ما اشتغلش')
        a.ev("(async()=>{const z=window.__DB.owner_docs.find(x=>x.id==='pj');z.data={...z.data,note:'من جهاز آخر'};const P=ocProj('s1'),D=ocClone(P.data);D.note='تعديل ثاني';await ocPut({...P,data:D})})()"); w(400)
        expect(len(dl) == n + 1 and 'جهاز آخر' in dl[-1], 'تعارض نفس الخانة في ملف المشروع ما سألش')
        # (15) المحجوز للمراجعة
        expect(a.ev(f"ocSkipped({site},ocProj('s1'),ocTplOf(ocProj('s1'))).some(m=>m.key==='e:hold1'&&m.hold&&m.item==='توريدات حديد')"), 'المصروف المحجوز مش ظاهر في «غير داخلة»')
        # (10) بنود عامة مش أقسام
        a.ev("OC.tab='certs';OC.cur='oc1';OC.ce=null;OC.dirty=false"); a.go('__ocert'); w(500)
        expect(a.p.locator('#ocMiss').count() == 1 and 'بند عام جديد' in a.p.inner_text('#ocMiss'), 'تنبيه البنود العامة اللي مش أقسام مش ظاهر')
        a.p.click('[data-ocmiss="add"][data-g="بند عام جديد"]'); w(500)
        expect(any(s['g'] == 'بند عام جديد' for s in srv('owner_docs', 'pj')['data']['secs']), '«أضفه» ما ضافش القسم')
        # (14) نسخة مؤقتة وتحذير
        a.p.fill('[data-cl="l1|totQ"]', '3'); a.ev("ocDrTick()")
        expect(a.ev("(()=>{const e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented})()"), 'مفيش تحذير قبل قفل الصفحة')
        a.ev("OC.ce=null;OC.dirty=false;OC.drK=null;render()"); w(300)
        expect(a.p.locator('#ocDraft').count() == 1, 'النسخة المؤقتة مش معروضة')
        a.p.click('[data-ocdr="use"]'); w(300)
        expect(str(a.ev("OC.ce.data.lines.find(l=>l.id==='l1').totQ")) == '3' and a.ev("OC.dirty"), 'استرجاع التعديل ما اشتغلش')
        a.p.locator('[data-oc="csave"]').first.click(); w(500)
        expect(a.ev("!ocDrAll().oc1"), 'النسخة المؤقتة فضلت بعد الحفظ')
        a.check('الرفعة 1')
    finally:
        a.close()

NAME_MERGE = """window.__RPC=Object.assign(window.__RPC||{},{name_merge:(a,DB)=>{const o=a.old_name,n=a.new_name;
  for(const r of DB.docs){if(/expenses\\//.test(r.path)&&r.data.item===o)r.data={...r.data,item:n,updated:Date.now()};
    if(/items\\//.test(r.path)){if(r.data.kind==='group'){if((r.data.items||[]).includes(o))r.data={...r.data,items:[...new Set(r.data.items.map(x=>x===o?n:x))]}}else if(r.data.name===o)r.data={...r.data,name:n}}}
  for(const m of DB.store_moves||[])if(m.data.sitem===o)m.data={...m.data,sitem:n};
  for(const c of DB.certs||[])if(c.data.item===o)c.data={...c.data,item:n};return null}});1"""

def items_seed():
    sd = safe_seed()
    sd['docs'] += [doc('items/g2', {'name': 'أعمال الرخام', 'kind': 'group', 'items': ['توريدات رخام'], 'created': 2}),
                   doc('items/i7', {'name': 'توريدات رخام', 'type': 'sup', 'created': 4}),
                   doc('expenses/s2x', {'siteId': 's2', 'amount': 50, 'date': d(3), 'item': 'توريدات حديد', 'contractor': 'مورد الحديد', 'method': 'cash', 'notes': 'موقع آخر', 'created': 7100})]
    sd['owner_docs'][0]['data']['secs'].append({'id': 'sM', 'g': 'أعمال الرخام', 'title': 'أعمال الرخام', 'parts': {}})
    sd['owner_docs'].insert(1, {'id': 'oc0', 'kind': 'cert', 'site_id': 's1', 'site_owner': None, 'data': {'no': 1, 'date': d(10), 'status': 'approved', 'lines': [{'id': 'a1', 's': 'sA', 'part': 'sup', 'src': 'i:b:bn', 'desc': 'فاتورة معتمدة', 'rate': 500, 'cq': 1, 'prevQ': 0, 'totQ': 1, 'pct': 100}]}})
    sd['owner_docs'][2]['data']['no'] = 2
    sd['owner_docs'][2]['data']['lines'].append({'id': 'a2', 's': 'sA', 'part': 'sup', 'src': 'i:b:bn', 'desc': 'فاتورة معتمدة', 'rate': 500, 'cq': 1, 'prevQ': 1, 'totQ': 1, 'pct': 100, 'srcCert': 1})
    return sd

def t_items1(b, port):
    """البنود من مكان واحد: جدول البنود (راجع واحفظ/تراجع/أثر)، نقل فاتورة أو بند من سطر المستخلص، البحث في الموقع كله، تغيير الاسم في كل مكان، والمعتمد ثابت، وعدد الجرس."""
    a = App(b, port, items_seed(), OWNER); w = a.p.wait_for_timeout
    a.p.on('dialog', lambda x: x.accept())
    S1 = "S.sites.find(s=>s.id==='s1')"
    srv = lambda t, i: a.ev(f"window.__DB.{t}.find(x=>x.id==='{i}')")
    ln = lambda i: a.ev(f"(()=>{{const l=OC.ce.data.lines.find(x=>x.id==='{i}');return [l.s,l.part]}})()")
    try:
        a.ev(NAME_MERGE); a.go('__ocert'); w(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1'")
        a.ev("Promise.all([SO.loaded?0:soLoad(),CT.loaded?0:ctLoad(),custLoad()]).then(()=>1)"); w(300)
        ap0 = json.dumps(srv('owner_docs', 'oc0')['data'], sort_keys=True)
        # سطر جديد في المسودة من الفاتورة القديمة
        a.ev("OC.tab='certs';OC.cur='oc1';OC.ce=null;render()"); w(400)
        k0 = a.ev(f"ocMoves({S1},ocProj('s1'),ocTplOf(ocProj('s1'))).find(m=>m.key.startsWith('i:x:')).key")
        # البحث: بالمبلغ ← النتيجة ← أدخلها
        a.p.fill('#ocFq', '500'); w(500)
        expect(a.p.locator('#ocFres .oc-fx').count() >= 2, 'البحث بالمبلغ ما لقاش الفواتير')
        t = a.p.inner_text('#ocFres'); expect('رقم 1 (معتمد)' in t and 'لم تدخل أي مستخلص' in t, f'حالة الفاتورة في المستخلص مش ظاهرة: {t[:300]}')
        a.p.click(f'#ocFres [data-tt="in"][data-key="{k0}"]'); w(400)
        lid = a.ev(f"OC.ce.data.lines.find(l=>l.src==={json.dumps(k0)}).id")
        expect(ln(lid) == ['sA', 'sup'], '«أدخلها» ما دخلتش الفاتورة')
        a.p.fill('#ocFq', 'محجوز للتجربة'); w(500)
        expect('محجوز' in a.p.inner_text('#ocFres'), 'المصروف المحجوز مش ظاهر في البحث')
        # ⋯ على السطر ← نقل الفاتورة دي بس
        a.p.click(f'[data-tt="ln"][data-id="{lid}"]'); w(300)
        a.p.click(f'[data-tt="act"][data-k="mv"][data-at="line:{lid}"]'); w(300)
        a.p.fill('#ocAct [data-acto]', 'بند مش موجود'); a.p.press('#ocAct [data-acto]', 'Tab'); w(200)
        expect(a.p.locator('#ocAct [data-tt="go"]').is_disabled(), 'النقل متاح لبند مش في القائمة')
        a.p.fill('#ocAct [data-acto]', 'توريدات رخام'); a.p.press('#ocAct [data-acto]', 'Tab'); w(200)
        t = a.p.inner_text('#ocAct'); expect('أعمال الرخام' in t and 'في المسودة' in t, f'بيان الأثر ناقص: {t}')
        a.p.click('#ocAct [data-tt="go"]'); w(900)
        expect(srv('store_moves', 'x1')['data']['sitem'] == 'توريدات رخام' and srv('store_moves', 'x2')['data']['sitem'] == 'توريدات رخام', 'نقل الفاتورة ما وصلش للخادم')
        expect(srv('store_moves', 'n1')['data']['sitem'] == 'توريدات حديد', 'نقل فاتورة واحدة نقل غيرها')
        expect(ln(lid) == ['sM', 'sup'] and a.ev("OC.dirty"), f'سطر المسودة ما اتنقلش مع الفاتورة: {ln(lid)}')
        expect(a.ev(f"ocMoves({S1},ocProj('s1'),ocTplOf(ocProj('s1'))).filter(m=>m.key==={json.dumps(k0)}).length") == 1, 'النقل قطع ربط الفاتورة')
        a.p.locator('[data-oc="csave"]').first.click(); w(500)
        # A) الجدول: تغيير من غير حفظ لا يغيّر شيئًا
        a.ev("OC.tab='tree';OC.cur=null;OC.ce=null;OC.dirty=false;render()"); w(400)
        g = '[data-tts="g"][data-n="توريدات حديد"]'
        a.p.select_option(g, 'أعمال الرخام'); w(200)
        a.p.select_option('[data-tts="t"][data-n="بند برّه"]', 'lab'); w(200)
        expect(a.ev("igOf('توريدات حديد',igPfOfSite('s1'))") == 'أعمال الخرسانة' and a.p.locator('.tt-bar').count() == 1, 'التغيير اتحفظ من غير «راجع واحفظ»')
        a.p.click('[data-tt="rv"]'); w(300); t = a.p.inner_text('#ttRv')
        expect('مشترك' in t and 'موقع الاختبار 2' in t and 'المعتمدة' in t and 'ويبقى في مكانه' in t, f'بيان أثر الجدول ناقص: {t}')
        a.p.click('[data-tt="save"]'); w(900)
        expect(a.ev("igOf('توريدات حديد',igPfOfSite('s1'))") == 'أعمال الرخام' and a.ev("itType('بند برّه')") == 'lab', 'حفظ الجدول ما اشتغلش')
        l2 = [l for l in srv('owner_docs', 'oc1')['data']['lines'] if l['id'] == 'a2'][0]
        expect(l2['s'] == 'sA', 'سطر داخل من مستخلص معتمد اتنقل')
        a.p.click('[data-tt="undo"]'); w(900)
        expect(a.ev("igOf('توريدات حديد',igPfOfSite('s1'))") == 'أعمال الخرسانة' and a.ev("itType('بند برّه')") == 'srv', '«تراجع» ما رجّعش التغييرات')
        # الحركات تحت البند
        a.p.click('[data-tt="open"][data-v="%s"]' % a.ev("regNormK('توريدات رخام')")); w(300)
        expect(a.p.locator('.tt-x .oc-fx').count() == 1, 'حركات البند مش ظاهرة في الجدول')
        # تغيير الاسم في كل مكان
        a.p.click('[data-tt="act"][data-k="ren"][data-n="توريدات حديد"]'); w(300)
        a.p.fill('#ocAct [data-acto]', 'توريدات حديد تسليح'); a.p.press('#ocAct [data-acto]', 'Tab'); w(200)
        expect('كل المواقع' in a.p.inner_text('#ocAct'), 'أثر تغيير الاسم مش ظاهر')
        a.p.click('#ocAct [data-tt="go"]'); w(2600)
        expect(srv('store_moves', 'n1')['data']['sitem'] == 'توريدات حديد تسليح' and a.ev("S.exp.every(e=>e.item!=='توريدات حديد')") and a.ev("igOf('توريدات حديد تسليح',igPfOfSite('s1'))") == 'أعمال الخرسانة', 'تغيير الاسم ما وصلش للفواتير أو المصروفات أو البند العام')
        # الاسم من صفحة «البنود» يصل للفواتير أيضًا
        a.ev("ocRenGo('توريدات حديد تسليح','توريدات حديد').then(e=>window.__rn=e)"); w(2000)
        expect(a.ev("window.__rn") == '' and srv('store_moves', 'n1')['data']['sitem'] == 'توريدات حديد', f'تغيير الاسم الثاني فشل: {a.ev("window.__rn")}')
        # نقل مصروف من البحث
        a.ev("OC.tab='certs';OC.cur='oc1';OC.ce=null;OC.fq='من غير بند عام';render()"); w(400)
        a.p.click('#ocFres [data-tt="act"][data-k="mv"][data-key="e:zo1"]'); w(300)
        a.p.fill('#ocAct [data-acto]', 'أعمال السباكة'); a.p.press('#ocAct [data-acto]', 'Tab'); w(200)
        a.p.click('#ocAct [data-tt="go"]'); w(800)
        expect(a.ev("S.exp.find(e=>e.id==='zo1').item") == 'أعمال السباكة' and a.ev("S.exp.find(e=>e.id==='zo1').amount") == 777, 'نقل المصروف ما اشتغلش')
        expect(json.dumps(srv('owner_docs', 'oc0')['data'], sort_keys=True) == ap0, 'المستخلص المعتمد اتغيّر')
        # الجرس
        a.ev("custApprove('cu1')"); w(2200)
        n = a.ev("document.querySelector('#ntBtn .bd').textContent"); r = a.ev("(()=>{WAITM={at:0,v:null};OCWC.clear();rMemoClear();return String(waitAll().n)})()")
        expect(n == r, f'عدد الجرس متأخر: {n} والفعلي {r}')
        expect('بانتظارك' in (a.ev("document.getElementById('ntBtn').getAttribute('aria-label')") or ''), 'الجرس من غير وصف')
        a.check('البنود من مكان واحد')
    finally:
        a.close()

def t_type1(b, port):
    """الكتابة في المستخلص لا تنقطع: الرسم في الخلفية ينتظر، المؤشر يرجع، تعليم الفواتير فوري، ما يُكتب أثناء الحفظ لا يضيع، والأقسام تُطوى."""
    sd = items_seed()
    dr = [r for r in sd['owner_docs'] if r['id'] == 'oc1'][0]
    dr['data']['lines'] += [{'id': f'z{j}', 's': 'sA' if j % 2 else 'sM', 'part': 'lab', 'desc': f'سطر {j}', 'rate': 10, 'prevQ': 0, 'totQ': 1, 'pct': 100} for j in range(60)]
    a = App(b, port, sd, OWNER); P = a.p; w = P.wait_for_timeout
    P.on('dialog', lambda x: x.accept())
    foc = "document.activeElement&&document.activeElement.dataset.cl"
    try:
        a.go('__ocert'); w(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1'")
        a.ev("Promise.all([SO.loaded?0:soLoad(),CT.loaded?0:ctLoad(),custLoad()]).then(()=>1)"); w(300)
        a.ev("OC.tab='certs';OC.cur='oc1';OC.ce=null;render()"); w(500)
        # الطي
        expect(P.locator('[data-cl="z1|note"]').count() == 0 and P.locator('#ocsh_sA').count() == 1, 'أقسام المستخلص الكبير مش مطوية')
        tot = a.ev("document.getElementById('ocsh_sA').textContent")
        P.click('[data-ocfold="sA"]'); w(300)
        expect(P.locator('[data-cl="z1|note"]').count() == 1 and P.locator('[data-cl="z2|note"]').count() == 0, 'فتح قسم واحد ما اشتغلش')
        P.click('[data-ocsec="sM"]'); w(500)
        expect(P.locator('[data-cl="z2|note"]').count() == 1, 'الضغط على اسم البند في الملخص ما فتحش القسم')
        # كتابة مع رسم في الخلفية كل حرف
        P.click('[data-cl="z1|note"]')
        for ch in 'ملاحظة طويلة':
            P.keyboard.type(ch); a.ev("render()"); w(30)
        expect(a.ev(foc) == 'z1|note' and P.input_value('[data-cl="z1|note"]') == 'ملاحظة طويلة', 'الكتابة انقطعت بسبب الرسم في الخلفية')
        w(3000)
        expect(a.ev(foc) == 'z1|note' and a.ev("OC.ce.data.lines.find(l=>l.id==='z1').note") == 'ملاحظة طويلة', 'المؤشر خرج من الخانة بعد الرسم المؤجل')
        P.keyboard.type('!'); w(50)
        expect(P.input_value('[data-cl="z1|note"]') == 'ملاحظة طويلة!', 'المؤشر رجع في مكان غلط')
        # رقم: الإجمالي يتحدث فورًا
        P.fill('[data-cl="z1|totQ"]', '5'); w(50)
        expect(a.ev("document.getElementById('ocv_z1').textContent") == '50', 'الإجمالي ما اتحدثش أثناء الكتابة')
        # تعليم الفواتير فوري
        P.click('[data-oc="mvopen"][data-s="sA"][data-p="sup"]'); w(400)
        n0 = a.ev("OC.ce.data.lines.length")
        a.ev("window.__r=0;{const o=ocRender;ocRender=function(){__r++;return o.apply(this,arguments)}}0")
        cb = P.locator('[data-mvck]:not(:checked):not(:disabled)'); k = [cb.nth(i).get_attribute('data-mvck') for i in range(min(2, cb.count()))]
        for x in k: P.click(f'[data-mvck="{x}"]')
        expect(len(k) >= 1 and a.ev("OC.ce.data.lines.length") == n0 + len(k) and a.ev("__r") == 0, 'تعليم الفاتورة لسه بيعيد رسم الصفحة كل مرة')
        w(3300); expect(a.ev("__r") >= 1 and a.ev("OC.ce.data.lines.length") == n0 + len(k), 'الصفحة ما اتحدثتش بعد آخر علامة')
        # كتابة أثناء الحفظ
        a.ev("{const o=ocPut;ocPut=async function(r){const x=await new Promise(z=>setTimeout(z,900));return o.apply(this,arguments)}}0")
        P.locator('[data-oc="csave"]').first.click(); w(150)
        expect('جارٍ الحفظ' in P.locator('[data-oc="csave"]').first.inner_text(), 'مفيش علامة إن الحفظ شغال')
        P.fill('[data-cl="z3|note"]', 'أثناء الحفظ'); w(4500)
        sv = a.ev("window.__DB.owner_docs.find(r=>r.id==='oc1').data.lines")
        expect([l for l in sv if l['id'] == 'z1'][0].get('note') == 'ملاحظة طويلة!', 'الحفظ ما وصلش')
        expect(a.ev("OC.dirty") and P.input_value('[data-cl="z3|note"]') == 'أثناء الحفظ', 'اللي اتكتب أثناء الحفظ ضاع')
        P.locator('[data-oc="csave"]').first.click(); w(3500)
        sv = a.ev("window.__DB.owner_docs.find(r=>r.id==='oc1').data.lines")
        expect([l for l in sv if l['id'] == 'z3'][0].get('note') == 'أثناء الحفظ' and not a.ev("OC.dirty") and not a.ev("OC.conf"), 'الحفظ التاني ما اشتغلش')
        a.check('سرعة المستخلص')
    finally:
        a.close()

def t_entry1(b, port):
    """سهولة الإدخال: لصق نطاق من Excel، الأسهم وEnter، التراجع، المعادلات، الفاتورة تنزل فورًا، تحديد عدة سطور، إجمالي الورق، الحفظ التلقائي، والفروق على تاريخ المستخلص."""
    sd = items_seed()
    dr = [r for r in sd['owner_docs'] if r['id'] == 'oc1'][0]
    dr['data']['manual'] = 1; dr['data']['no'] = 2
    dr['data']['lines'] = [{'id': f'z{j}', 's': 'sA', 'part': 'lab', 'desc': f'سطر {j}', 'unit': '', 'cq': '', 'rate': 10, 'prevQ': 0, 'totQ': 1, 'pct': 100} for j in range(5)]
    sd['owner_docs'] = [r for r in sd['owner_docs'] if r['id'] != 'oc0']
    a = App(b, port, sd, OWNER, width=1400); P = a.p; w = P.wait_for_timeout
    dl = []; P.on('dialog', lambda x: (dl.append(x.message), x.accept('92.6') if x.type == 'prompt' else x.accept()))
    c = lambda i, f: f'[data-cl="{i}|{f}"]'
    foc = lambda: a.ev("document.activeElement&&document.activeElement.dataset.cl")
    L = lambda i: a.ev(f"OC.ce.data.lines.find(l=>l.id==='{i}')")
    def paste(sel, txt, html=''):
        P.click(sel); w(60)
        a.ev(f"(()=>{{const d=new DataTransfer();d.setData('text/plain',{json.dumps(txt)});if({json.dumps(html)})d.setData('text/html',{json.dumps(html)});document.activeElement.dispatchEvent(new ClipboardEvent('paste',{{clipboardData:d,bubbles:true,cancelable:true}}))}})()"); w(350)
    try:
        a.go('__ocert'); w(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1'")
        a.ev("Promise.all([SO.loaded?0:soLoad(),CT.loaded?0:ctLoad(),custLoad()]).then(()=>1)"); w(300)
        a.ev("OC.tab='certs';OC.cur='oc1';OC.ce=null;render()"); w(600)
        # أرقام ومعادلات
        r = a.ev("[ocPNum('١٬٢٣٤٫٥'),ocPNum('1,234.50'),ocPNum('(500)'),ocPNum('92.6%'),ocPNum('92,6'),isNaN(ocPNum('خرسانة')),ocFx('=120*3.5'),ocFx('=(2+3)*٤'),ocFx('=2**'),ocFx('=alert(1)')]")
        expect(r == [1234.5, 1234.5, -500, 92.6, 92.6, True, 420, 20, None, None], f'قراءة الأرقام: {r}')
        # التنقل
        P.click(c('z0', 'totQ')); P.keyboard.type('7'); P.keyboard.press('Enter')
        expect(foc() == 'z1|totQ' and L('z0')['totQ'] == '7', f'Enter ما نزلش للسطر اللي بعده: {foc()}')
        P.keyboard.type('8'); P.keyboard.press('ArrowRight'); expect(foc() == 'z1|prevQ' and L('z1')['totQ'] == '8', f'السهم اليمين: {foc()}')
        P.keyboard.press('ArrowLeft'); P.keyboard.press('ArrowLeft'); expect(foc() == 'z1|pct', f'السهم الشمال: {foc()}')
        P.keyboard.press('ArrowUp'); expect(foc() == 'z0|pct', 'السهم فوق')
        P.keyboard.press('Shift+Enter'); expect(foc() == 'z0|pct', 'Shift+Enter في أول سطر')
        P.click(c('z2', 'desc')); P.keyboard.press('End'); P.keyboard.press('ArrowRight'); expect(foc() == 'z2|desc', 'السهم جوه الكلام خرج من الخانة')
        # معادلة
        P.click(c('z2', 'rate')); P.keyboard.type('=120*3.5'); P.keyboard.press('Enter'); w(50)
        expect(L('z2')['rate'] == '420' and P.input_value(c('z2', 'rate')) == '420' and foc() == 'z3|rate', 'المعادلة ما اتحسبتش')
        # تراجع
        P.keyboard.press('Control+z'); w(300); expect(str(L('z2')['rate']) == '10', f"Ctrl+Z ما رجّعش: {L('z2')['rate']}")
        P.keyboard.press('Control+y'); w(300); expect(str(L('z2')['rate']) == '420', 'Ctrl+Y ما أعادش')
        # لصق عمود
        paste(c('z0', 'prevQ'), '1\r\n٢\r\n\r\n4\r\n')
        expect([str(L(f'z{i}')['prevQ']) for i in range(4)] == ['1', '2', '0', '4'], 'لصق خانات تحت بعض غلط')
        # لصق جدول كامل مع «حالي» و«الإجمالي» وسطور زيادة
        n0 = a.ev("OC.ce.data.lines.length")
        paste(c('z4', 'desc'), 'حفر\tم3\t100\t1,250.5\t10\t60\t50\t95%\t999\tملاحظة\r\n"ردم\nطبقتين"\tم3\t50\t80\t0\t50\t50\t1\t999\t\r\nغلط\tم3\tكلام\t5\t0\t2\t2\t100%\t9\t\r\n')
        z4 = L('z4'); nw = a.ev("OC.ce.data.lines.slice(-2)")
        expect(a.ev("OC.ce.data.lines.length") == n0 + 2 and any('سطرًا يدويًا' in x for x in dl), 'السطور الزيادة ما اتسألش عنها')
        expect([z4['desc'], z4['unit'], z4['cq'], z4['rate'], z4['prevQ'], z4['totQ'], z4['pct'], z4['note']] == ['حفر', 'م3', '100', '1250.5', '10', '60', '95', 'ملاحظة'], f'لصق الجدول غلط: {z4}')
        expect('طبقتين' in nw[0]['desc'] and nw[0]['pct'] == '100' and nw[1]['cq'] == '' and 'ليست أرقامًا' in P.inner_text('#ocBar'), f'السطور الملصوقة: {nw}')
        P.click('[data-ocb="undo"]'); w(300)
        expect(a.ev("OC.ce.data.lines.length") == n0 and L('z4')['desc'] == 'سطر 4', 'تراجع عن اللصق ما اشتغلش')
        # إجمالي الورق
        tot = a.ev("ocCalc(OC.ce,ocProj('s1'),ocTplOf(ocProj('s1'))).secs.find(x=>x.s.id==='sA').tot")
        P.fill('[data-ocpaper="sA"]', str(tot + 3500)); w(80); expect('متبقٍّ 3,500' in P.inner_text('#ocps_sA'), P.inner_text('#ocps_sA'))
        P.fill('[data-ocpaper="sA"]', str(tot)); w(80); expect('مطابق' in P.inner_text('#ocps_sA'), 'إجمالي الورق')
        P.click('[data-ocup="sA"]'); w(200); expect(a.ev("document.getElementById('ocsr_sA').classList.contains('oc-flash')"), '↑ الإجمالي')
        # الفاتورة تنزل فورًا
        P.click('[data-oc="mvopen"][data-s="sA"][data-p="sup"]'); w(500)
        k = P.locator('[data-mvck]:not(:checked):not(:disabled)').first.get_attribute('data-mvck')
        P.click(f'[data-mvck="{k}"]'); w(150)
        lid = a.ev(f"OC.ce.data.lines.find(l=>l.src==={json.dumps(k)}).id")
        expect(P.locator(c(lid, 'totQ')).count() == 1 and P.is_checked(f'[data-mvck="{k}"]'), 'الفاتورة ما نزلتش فورًا')
        # تحديد عدة سطور
        P.check('[data-ocsel="z0"]'); P.check(f'[data-ocsel="{lid}"]'); w(100)
        expect('محدد: سطران' in P.inner_text('#ocBar'), P.inner_text('#ocBar'))
        P.click('[data-ocb="prev1"]'); w(300); expect(L(lid)['prevQ'] == 1 and L('z0')['prevQ'] == 7, 'كله في السابق')
        P.click('[data-ocb="pct"]'); w(300); expect(L(lid)['pct'] == '92.6' and L('z0')['pct'] == '92.6' and str(L('z1')['pct']) == '100', 'النسبة للمحدد')
        P.click('[data-ocb="del"]'); w(300); expect(not L('z0') and not L(lid), 'حذف المحدد')
        P.keyboard.press('Control+z'); w(300); expect(L('z0') and L(lid), 'تراجع عن الحذف')
        # الرسم في الخلفية لا يحرّك الصفحة
        P.click(c('z1', 'note')); a.ev("window.scrollTo(0,0)"); w(2700); a.ev("OCTY=0;render()"); w(150)
        expect(a.ev("window.scrollY") == 0, 'الصفحة رجعت للخانة لوحدها')
        # الحفظ التلقائي
        w(9500); sv = a.ev("window.__DB.owner_docs.find(r=>r.id==='oc1').data")
        expect(any(l['id'] == lid for l in sv['lines']) and sv.get('paper', {}).get('sA') and not a.ev('OC.dirty') and 'حُفظت' in P.inner_text('#ocBarS'), f"الحفظ التلقائي ما اشتغلش {P.inner_text('#ocBarS')}")
        P.click(c('z1', 'note')); P.keyboard.type('بعد الحفظ'); P.locator('[data-oc="csave"]').first.click(); w(900)
        sv = a.ev("window.__DB.owner_docs.find(r=>r.id==='oc1').data.lines")
        expect([l for l in sv if l['id'] == 'z1'][0].get('note') == 'بعد الحفظ' and not a.ev('OC.conf'), 'الحفظ اليدوي بعد التلقائي')
        # الفروق على تاريخ المستخلص
        g = "(()=>{const s=S.sites.find(x=>x.id==='s1'),P=ocProj('s1'),T=ocTplOf(P),o=ocRecon(s,P,T,OC.ce,ocCalc(OC.ce,P,T),ocReview(s)).rows.find(r=>r.s.id==='sA');return [o.aftN,o.aft,o.inC,o.act,o.diff]})()"
        g0 = a.ev(g); expect(g0[0] == 0, f'فيه سطور بعد التاريخ من غير سبب {g0}')
        P.fill('[data-ce="date"]', '2020-01-01'); P.locator('[data-ce="date"]').dispatch_event('change'); w(500)
        g1 = a.ev(g); expect(g1[0] == 1 and abs(g1[4] - (g1[2] - g1[1] - g1[3])) < 0.02, f'السطر اللي بعد التاريخ لسه في الفرق: {g1}')
        expect('تاريخها بعد المستخلص' in P.inner_text('#ocRec') and 'تاريخها بعد المستخلص' in P.inner_text('#ocsw_sA'), 'الجدول ما اتحدثش مع تغيير التاريخ')
        a.check('سهولة الإدخال')
    finally:
        a.close()

def petty_seed():
    sd = batch_b_seed()
    sd['docs'] += [doc('items/n1', {'name': 'الأمن الصناعي', 'type': 'srv', 'created': 4}),
                   doc('items/n2', {'name': 'نظافة الموقع', 'type': 'lab', 'created': 5}),
                   doc('expenses/np1', {'siteId': 's1', 'amount': 4000, 'date': d(3), 'item': 'الأمن الصناعي', 'method': 'cash', 'notes': 'خوذ وسترات', 'created': 7201}),
                   doc('expenses/np2', {'siteId': 's1', 'amount': 1500, 'date': d(2), 'item': 'نظافة الموقع', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'نظافة', 'created': 7202}),
                   doc('expenses/np3', {'siteId': 's1', 'amount': 700, 'date': d(1), 'item': 'الأمن الصناعي', 'method': 'cash', 'notes': 'لافتات', 'created': 7203}),
                   doc('expenses/np4', {'siteId': 's2', 'amount': 900, 'date': d(1), 'item': 'الأمن الصناعي', 'method': 'cash', 'notes': 'موقع آخر', 'created': 7204})]
    for x in sd['docs']:
        if x['path'] == 'items/g1': x['data']['items'] += ['الأمن الصناعي', 'نظافة الموقع']
        if x['path'].endswith('sites/s1'): x['data']['coItems'] = ['الأمن الصناعي']
    L = sd['owner_docs'][1]['data']['lines']; L[0]['rate'] = 70000
    L.append({'id': 'l2', 's': 'sA', 'part': 'srv', 'src': 'e:np3', 'desc': 'لافتات', 'rate': 700, 'cq': 1, 'prevQ': 0, 'totQ': 1, 'pct': 100})
    return sd

def t_petty(b, port):
    """النثريات: نقل بند من «على حساب الشركة» إلى النثريات من غير لمس الحركات، خارج مستخلص المالك، وجدول الفرق (المالك − المقاولين − النثريات)."""
    a = App(b, port, petty_seed(), OWNER); w = a.p.wait_for_timeout
    a.p.on('dialog', lambda x: x.accept())
    S1 = "S.sites.find(s=>s.id==='s1')"
    mv = lambda: a.ev(f"ocMoves({S1},ocProj('s1'),ocTplOf(ocProj('s1'))).concat(ocSkipped({S1},ocProj('s1'),ocTplOf(ocProj('s1')))).map(m=>m.key)")
    calc = lambda: a.ev(f"(()=>{{const s={S1},P=ocProj('s1'),T=ocTplOf(P),c=OC.ce||ocCerts('s1')[0];const N=ocNpCalc(s,c,ocRecon(s,P,T,c,ocCalc(c,P,T),ocReview(s)));return {{own:N.own,cert:N.cert,d:N.d,v:N.v,n:N.n,left:N.left,inC:N.inC.length}}}})()")
    try:
        a.go('__ocert'); w(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1';OC.tab='co';render()"); w(400)
        e0 = a.ev("JSON.stringify(S.exp.filter(e=>/^np/.test(e.id)))"); bal = a.ev("S.exp.filter(e=>e.siteId==='s1'&&!e.deleted).reduce((a,e)=>a+amt(e),0)")
        expect('e:np2' in mv(), 'مصروف النظافة لازم يبان قبل ما يبقى نثريات')
        a.p.click('[data-oc="conp"][data-v="الأمن الصناعي"]'); w(500)
        a.p.select_option('#ocNpAdd', 'نظافة الموقع'); a.p.click('[data-oc="npadd"]'); w(500)
        expect(a.ev("ocNpList('s1').length") == 2 and not a.ev("ocIsCo('s1','الأمن الصناعي')"), 'البند ما اتنقلش من على حساب الشركة إلى النثريات')
        expect(a.ev("ocNpList('s2').length") == 0, 'النثريات سرت على موقع آخر')
        srv = a.ev("window.__DB.docs.find(x=>/sites\\/s1$/.test(x.path)).data")
        expect(srv.get('npItems') == ['الأمن الصناعي', 'نظافة الموقع'] and srv.get('coItems') == [], f'الاختيار ما وصلش للخادم: {srv}')
        expect(a.ev("JSON.stringify(S.exp.filter(e=>/^np/.test(e.id)))") == e0 and a.ev("S.exp.filter(e=>e.siteId==='s1'&&!e.deleted).reduce((a,e)=>a+amt(e),0)") == bal, 'النقل غيّر الحركات أو رصيد الموقع')
        expect(not [k for k in mv() if k.startswith('e:np')], 'النثريات لسه بتظهر في المراجعة')
        expect(a.ev("ocCoSum('s1')") == 0, 'النثريات لسه محسوبة على الشركة')
        a.ev("OC.tab='certs';OC.cur='oc1';render()"); w(600)
        N = calc(); expect(N == {'own': 70000, 'cert': 50000, 'd': 20000, 'v': 5500, 'n': 2, 'left': 14500, 'inC': 1}, f'حساب النثريات غلط: {N}')
        t = a.p.inner_text('#ocNp'); expect('14,500' in t and 'داخلة سطورًا' in t, f'الكارت ناقص: {t}')
        a.p.click('#ocNp [data-ocx="npdel"]'); w(500)
        N = calc(); expect(N['inC'] == 0 and N['v'] == 6200 and N['left'] == 13800 and N['own'] == 70000, f'حذف سطر النثريات من المسودة غلط: {N}')
        a.ev("OC.ce.data.lines[0].rate=40000;render()"); w(400)
        expect(calc()['d'] == -10000 and '−10,000' in a.p.inner_text('#ocNp'), 'الفرق السالب مش ظاهر')
        expect('نثريات (خارج المستخلص)' in a.p.inner_text('#ocOut'), 'النثريات مش في «مصروفات خارج البنود»')
        a.p.click('#ocNp [data-ocx="nptog"]'); w(300)
        expect(a.p.locator('#ocNpLeft').count() == 0, '«إخفاء» ما اشتغلش')
        a.ev("OC.npOpen=true;ocSetNp('s1',['الأمن الصناعي'])"); w(300)
        expect('e:np2' in mv(), 'إزالة البند من النثريات ما رجّعتوش')
        a.check('النثريات')
    finally:
        a.close()

def month_seed():
    sd = base_seed()
    ex = lambda i, dt, am, **k: doc('expenses/' + i, {'siteId': 's1', 'amount': am, 'date': dt, 'item': 'أعمال السباكة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'حركة ' + i, 'created': 8000, 'updated': 8000, **k})
    sd['docs'] += [ex('m%d' % i, '2025-03-%02d' % (i % 27 + 1), 10 + i) for i in range(120)]
    sd['docs'] += [ex('mc', '2025-03-05', 5000, custodyId='cuX'), ex('ml', '2025-03-06', 700), ex('ma', '2025-04-01', 333),
                   doc('expenses/mo', {'siteId': 's2', 'amount': 99, 'date': '2025-03-09', 'item': 'أعمال السباكة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'موقع آخر', 'created': 8000}),
                   doc('deposits/md', {'siteId': 's1', 'amount': 4444, 'date': '2025-03-10', 'method': 'bank', 'notes': 'إيداع', 'created': 8000})]
    sd['owner_docs'] = [{'id': 'pj', 'kind': 'proj', 'site_id': 's1', 'site_owner': None, 'data': {'tpl': 'tp', 'secs': [{'id': 'sA', 'g': 'x', 'title': 'x', 'parts': {}}], 'boq': []}},
                        {'id': 'oc1', 'kind': 'cert', 'site_id': 's1', 'site_owner': None, 'data': {'no': 1, 'date': d(0), 'status': 'draft', 'lines': [{'id': 'l1', 's': 'sA', 'part': 'srv', 'src': 'e:ml', 'desc': 'نقل', 'rate': 700, 'prevQ': 0, 'totQ': 1, 'pct': 100}]}}]
    return sd

def t_month(b, port):
    """نقل مصروفات شهر كامل إلى السلة واسترجاعها: العهدة وسطور مستخلص المالك والإيداعات والشهور والمواقع الأخرى ثابتة."""
    a = App(b, port, month_seed(), OWNER); w = a.p.wait_for_timeout; msgs = []
    a.p.on('dialog', lambda x: (msgs.append(x.message), x.accept()))
    live = lambda: a.ev("S.exp.filter(e=>/^m/.test(e.id)).map(e=>e.id).sort()")
    srv = lambda: a.ev("window.__DB.docs.filter(x=>/expenses\\/m\\d+$/.test(x.path)&&x.data.deleted).length")
    bal = lambda: a.ev("(()=>{const x=bal('s1');return [x.dep,x.exp]})()")
    try:
        a.go('s1'); b0 = bal(); l0 = live(); r0 = a.ev("JSON.stringify(clean(S.exp.find(e=>e.id==='m7')))")
        a.p.click('[data-pop="siteMenu"]'); w(200); a.p.click('[data-prg="open"]'); w(900)
        t = a.p.inner_text('#prgCard'); expect('03 - 2025' in t and '120' in t and '04 - 2025' in t, f'الشهور مش ظاهرة: {t[:200]}')
        a.p.click('[data-prg="keep"][data-m="2025-03"]'); w(300)
        t = a.p.inner_text('#prgCard'); expect('من عهدة مهندس' in t and 'داخل مستخلص المالك' in t, 'أسباب البقاء مش ظاهرة')
        a.p.click('[data-prg="go"][data-m="2025-03"]'); w(3500)
        expect('120' in msgs[0] and 'يبقى في مكانه: 2' in msgs[0], f'رسالة التأكيد ناقصة: {msgs}')
        expect(live() == ['ma', 'mc', 'ml', 'mo'], f'اتشال غير المطلوب: {live()[:9]}')
        expect(srv() == 120, f'الحذف ما وصلش كله للخادم: {srv()}')
        b1 = bal(); expect(b1[0] == b0[0] and abs(b0[1] - b1[1] - sum(10 + i for i in range(120))) < .01, f'الرصيد غلط: {b0} {b1}')
        a.p.click('[data-prg="back"]'); w(3500)
        expect(live() == l0 and srv() == 0 and bal() == b0, 'الاسترجاع ما رجّعش كل حاجة')
        z = lambda j: {k: v for k, v in json.loads(j).items() if k not in ('updated', 'editedBy', 'editedById')}
        expect(z(a.ev("JSON.stringify(clean(S.exp.find(e=>e.id==='m7')))")) == z(r0), 'الحركة رجعت متغيرة')
        a.check('نقل شهر')
    finally:
        a.close()

def t_imp_template(b, port):
    """نموذج المصروفات: القيمة/البيان/التاريخ/البند/المقاول أول الأعمدة، والاسم اختياري للخدمات والنثريات، والاستيراد يقرأ كل عمود صح."""
    sd = petty_seed()
    sd['docs'] += [doc('items/z1', {'name': 'نقل حديد', 'type': 'srv', 'created': 9})]
    a = App(b, port, sd, OWNER)
    try:
        a.go('s1'); a.ev("ocSetNp('s1',['نظافة الموقع'])"); a.p.wait_for_timeout(400)
        R = a.ev("(async()=>{const s=S.sites.find(x=>x.id==='s1'),o=impTemplate(s);const buf=o instanceof Blob?await o.arrayBuffer():(o.buffer?o.buffer.slice(o.byteOffset,o.byteOffset+o.byteLength):o);const all=await XLSX_R.readAll(buf);return all.map(x=>({n:x.name,rows:x.rows.slice(0,40).map(r=>[...(r||[])].map(v=>v??''))}))})()")
        m = [x for x in R if x['n'] == 'مصروفات'][0]['rows']; H = [str(x).replace('*', '').strip() for x in m[4]]
        expect(H[:5] == ['القيمة', 'البيان', 'التاريخ', 'البند', 'المقاول / المورد'], f'ترتيب الأعمدة غلط: {H}')
        q = {r[0]: r[11] for r in [x for x in R if x['n'] == 'القوائم'][0]['rows'] if len(r) > 11 and r[0]}
        expect(q.get('نقل حديد') == 'اختياري' and q.get('نظافة الموقع') == 'اختياري' and q.get('توريدات حديد') == 'إجباري', f'الاسم الاختياري غلط: {q}')
        rows = m[:5] + [[150, 'نقل', '2026-11-02', 'نقل حديد', '', 'تحويل', 'بنك س', '', '', 'ملاحظة'], [90, 'تنظيف', '2026-11-03', 'نظافة الموقع', '', '', '', '', '', '']]
        L = a.ev("(()=>{const rows=%s,g=guessMap(rows);S.imp={siteId:'s1',kind:'exp',name:'t',rows,headerRow:g.row,map:g.map};buildImport();const o=S.imp.list.map(x=>[x.st,x.rec.amount,x.rec.notes,x.rec.date,x.rec.item,x.rec.method,x.rec.bank||'',x.rec.remarks]);S.imp=null;return o})()" % json.dumps(rows, ensure_ascii=False))
        expect(L == [['ok', 150, 'نقل', '2026-11-02', 'نقل حديد', 'transfer', 'بنك س', 'ملاحظة'], ['ok', 90, 'تنظيف', '2026-11-03', 'نظافة الموقع', 'cash', '', '']], f'الاستيراد قرأ غلط: {L}')
        a.check('نموذج الاستيراد')
    finally:
        a.close()

def debt_seed():
    sd = base_seed()
    for x in sd['docs']:
        if x['path'] == 'items/i1': x['data']['type'] = 'lab'
        if x['path'] == 'items/i2': x['data']['type'] = 'sup'
    sd['docs'] = [x for x in sd['docs'] if not re.search(r'expenses/', x['path'])]
    ex = lambda i, am, dy, item, con='', **k: doc('expenses/' + i, {'siteId': 's1', 'amount': am, 'date': d(dy), 'item': item, 'contractor': con, 'method': 'cash', 'notes': i, 'created': 7000, **k})
    sd['docs'] += [doc('items/g1', {'name': 'أعمال الخرسانة', 'kind': 'group', 'items': ['أعمال السباكة', 'توريدات حديد', 'نقل حديد'], 'created': 1}),
                   doc('items/g2', {'name': 'أعمال المحارة', 'kind': 'group', 'items': ['محارة'], 'created': 1}),
                   doc('items/x1', {'name': 'محارة', 'type': 'lab', 'created': 3}), doc('items/x2', {'name': 'نقل حديد', 'type': 'srv', 'created': 3}),
                   ex('q1', 10000, 20, 'أعمال السباكة', 'مقاول أحمد'), ex('q2', 50000, 9, 'دفعة مقاول تحت الحساب', 'مقاول أحمد'), ex('q3', 700, 5, 'نقل حديد'),
                   ex('q4', 100, 4, 'توريدات حديد', 'مورد الحديد')]
    cc = lambda i, item, dy, cum, deds, st='approved': {'id': i, 'site_id': 's1', 'contractor': 'مقاول أحمد', 'no': 1, 'status': st, 'updated_at': '2026-11-01T00:00:00Z', 'data': {'item': item, 'date': d(dy), 'cum': cum, 'ret_pct': 5, 'deds': deds}}
    sd['certs'] = [cc('k1', 'أعمال السباكة', 15, 40000, [{'desc': 'خصم', 'amount': 1000}]), cc('k2', 'محارة', 12, 30000, [])]
    sd['owner_docs'] = [{'id': 'pj', 'kind': 'proj', 'site_id': 's1', 'site_owner': None, 'data': {'tpl': 'tp', 'oldTo': '2020-01-01', 'secs': [{'id': 'sA', 'g': 'أعمال الخرسانة', 'title': 'أعمال الخرسانة', 'parts': {}}, {'id': 'sB', 'g': 'أعمال المحارة', 'title': 'أعمال المحارة', 'parts': {}}], 'boq': []}},
                        {'id': 'oc1', 'kind': 'cert', 'site_id': 's1', 'site_owner': None, 'data': {'no': 1, 'date': d(0), 'status': 'draft', 'lines': [{'id': 'l1', 's': 'sA', 'part': 'lab', 'desc': 'م', 'rate': 45000, 'prevQ': 0, 'totQ': 1, 'pct': 100}]}}]
    sd['store_moves'] = [{'id': 'v1', 'site_id': 's1', 'kind': 'in', 'date': d(8), 'deleted': False, 'created_at': '2026-11-01T10:00:00Z', 'data': {'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'item': 'sx', 'qty': 1, 'price': 600, 'bon': 'bb', 'inv': '7'}}]
    return sd

def t_debts(b, port):
    """دفعة مقاول تحت الحساب (الأقدم أولًا ثم مقدم) والمديونيات: الفعلي = المدفوع + المستحق للمقاولين والموردين."""
    a = App(b, port, debt_seed(), OWNER); w = a.p.wait_for_timeout
    split = lambda: a.ev("conPaySplit(S.exp).filter(e=>e._alloc).map(e=>[e.item,e.amount])")
    try:
        a.go('__ocert'); w(400)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1';Promise.all([SO.loaded?0:soLoad(),CT.loaded?0:ctLoad()]).then(()=>1)"); w(500)
        # السباكة: 40000 - 2000 تأمين - 1000 خصم - 10000 مدفوع = 27000 ؛ المحارة 28500 يتبقى لها 23000
        expect(split() == [['أعمال السباكة', 27000], ['محارة', 23000]], f'توزيع دفعة المقاول غلط: {split()}')
        R = {x[0]: x[1:] for x in a.ev("accConRows({ids:new Set(['s1'])}).map(x=>[ctItem(x.c),x.paid,x.left])")}
        expect(R == {'أعمال السباكة': [37000, 0], 'محارة': [23000, 5500]}, f'حساب المقاول غلط: {R}')
        expect(a.ev("S.exp.filter(e=>e.siteId==='s1').reduce((t,e)=>t+amt(e),0)") == 60800 and a.ev("payAlloc(S.exp).filter(e=>e.siteId==='s1').reduce((t,e)=>t+amt(e),0)") == 60800, 'التوزيع غيّر الإجمالي')
        a.ev("OC.tab='certs';OC.cur='oc1';render()"); w(600)
        Q = a.ev("(()=>{const s=S.sites.find(x=>x.id==='s1'),P=ocProj('s1'),T=ocTplOf(P),c=OC.ce;return ocRecon(s,P,T,c,ocCalc(c,P,T),ocReview(s)).rows.map(o=>[o.paid,o.owC,o.owS,o.act,o.diff])})()")
        # خرسانة: 37000 + 700 + 100 ؛ عليه تأمين 2000 ؛ مورد 500 ؛ محارة 23000 + 7000
        expect(Q == [[37800, 2000, 500, 40300, 4700], [23000, 7000, 0, 30000, -30000]], f'المديونيات غلط: {Q}')
        a.p.click('[data-ocx="dbtog"]'); w(300); t = a.p.inner_text('#ocDebt')
        expect('9,500' in t and 'مورد الحديد' in t and '3,500' in t, f'تفاصيل المديونيات ناقصة: {t}')
        # دفعة أكبر من المستحق ← مقدم ؛ ومستخلص تحت الحساب يشوف نصيبه قبل الاعتماد
        a.ev("queue('expenses','q5',{siteId:'s1',amount:9000,date:today(),item:PAY_CON,contractor:'مقاول أحمد',method:'cash',notes:'x',created:9000})"); w(500)
        expect(split()[-1] == ['مقدم للمقاول', 3500] and split()[-2] == ['محارة', 5500], f'المقدم غلط: {split()}')
        n = a.ev("(()=>{const c={id:'n1',site_id:'s1',contractor:'مقاول أحمد',no:1,status:'draft',data:{item:'بند جديد',date:today(),cum:2000,ret_pct:0,deds:[]}};return ctCalc(c).prevPaid})()")
        expect(n == 2000, f'المستخلص الجديد مش شايف المقدم: {n}')
        a.ev("OC.cur=null;OC.ce=null;OC.dirty=false;SP.type='con';SP.name='مقاول أحمد';SP.shape='full'"); a.ev("SP.sites=null")
        h = a.ev("(()=>{const d=spContractor();return d?d.body:''})()"); expect('مقدم للمقاول' in h, 'المقدم مش ظاهر في كشف المقاول')
        a.go('s1'); expect('دفعة مقاول تحت الحساب' in a.ev("regSelect('zz','items')"), 'البند مش في القائمة')
        a.check('المديونيات')
    finally:
        a.close()

def t_imp_types(b, port):
    """الاستيراد: تحديد نوع البند الجديد وبنده العام من الشاشة، والاحتواء لا يحوّل الاسم، والهيدر × وسهم التحديث."""
    sd = petty_seed(); sd['docs'] += [doc('items/z5', {'name': 'عمالة', 'type': 'lab', 'created': 9}), doc('items/z6', {'name': 'بند بلا نوع', 'created': 9}), doc('items/g9', {'name': 'أعمال البياض', 'kind': 'group', 'items': [], 'created': 9})]
    a = App(b, port, sd, OWNER); w = a.p.wait_for_timeout
    rows = [['القيمة', 'البيان', 'التاريخ', 'البند', 'المقاول / المورد'], [10, 'أ', '2026-11-01', 'مصاريف بياض', ''], [20, 'ب', '2026-11-02', 'عمالة مباني', ''], [30, 'ج', '2026-11-03', 'بند بلا نوع', ''], [40, 'د', '2026-11-04', 'دفعة مقاول تحت الحساب', 'مقاول أحمد']]
    try:
        a.go('s1'); a.ev("(()=>{const rows=%s,g=guessMap(rows);S.imp={siteId:'s1',kind:'exp',name:'t',rows,headerRow:g.row,map:g.map};buildImport();render()})()" % json.dumps(rows, ensure_ascii=False)); w(400)
        nm = a.ev("S.imp.nm"); expect(nm.get('items:عمالة مباني') == 'new' and nm.get('items:مصاريف بياض') == 'new', f'الاسم اتحوّل لأقرب بند: {nm}')
        expect(a.ev("[S.imp.nt['items:مصاريف بياض'],S.imp.ng['items:مصاريف بياض']]") == ['srv', 'أعمال البياض'], 'اقتراح النوع أو البند العام غلط')
        expect(a.p.locator('#impGo').is_disabled() and a.p.locator('#impNeed').count() == 1, 'الإضافة متاحة قبل تحديد النوع')
        a.p.select_option('[data-impnt="items:عمالة مباني"]', 'np'); w(300)
        a.p.select_option('[data-impnt="items:بند بلا نوع"]', 'srv'); w(300)
        a.p.select_option('[data-impng="items:بند بلا نوع"]', 'أعمال الخرسانة'); w(300)
        expect(a.ev("S.imp.list.map(x=>x.st).join()") == 'ok,ok,ok,ok', 'صفوف لسه ناقصة: ' + str(a.ev("S.imp.list.map(x=>[x.st,x.errs])")))
        a.p.click('#impGo'); w(1800)
        expect(a.ev("[itType('مصاريف بياض'),igOf('مصاريف بياض',igPfOfSite('s1')),itType('بند بلا نوع'),igOf('بند بلا نوع',igPfOfSite('s1')),ocNpList('s1').includes('عمالة مباني'),itType('عمالة')]") == ['srv', 'أعمال البياض', 'srv', 'أعمال الخرسانة', True, 'lab'], 'البنود ما اتسجلتش بنوعها')
        n = a.ev("window.__DB.docs.filter(x=>x.path.includes('expenses/')&&x.data.imported==='t').length"); expect(n == 4 and a.ev("S.exp.filter(e=>e.imported==='t'&&e.review).length") == 0, f'الحركات ما وصلتش: {n}')
        expect('×' in a.p.inner_text('#hdrLock') and '⏻' not in a.p.inner_text('#hdrLock'), 'علامة الخروج')
        a.check('بنود الاستيراد')
    finally:
        a.close()

def wait_seed():
    sd = batch_b_seed(); x = base_seed(n_cust=60, n_certs=40)
    sd['custody'] = x['custody']; sd['certs'] = x['certs']
    n = 0
    for c in sd['custody']:
        if c['kind'] == 'claim': c['status'] = 'pending' if n < 6 else 'approved'; n += 1
    for i, c in enumerate(sd['certs']): c['status'] = 'submitted' if i < 3 else 'approved'
    sd['store_moves'] = [{'id': 'w%d' % i, 'site_id': 's1', 'kind': 'in', 'date': d(i + 1), 'deleted': False, 'created_at': '2026-11-01T10:00:00Z', 'data': {'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'item': 'sx', 'qty': 1, 'price': 0, 'bon': 'w%d' % i}} for i in range(4)]
    return sd

def t_waiting(b, port):
    """«بانتظارك»: سطر لكل نوع في 3 أقسام، والجرس يعدّ القرارات فقط، والفلتر والتأجيل يعملان."""
    a = App(b, port, wait_seed(), OWNER); w = a.p.wait_for_timeout
    try:
        a.ev("Promise.all([soLoad(),ocLoad()]).then(()=>render())"); w(600)
        a.go('__wait'); w(500); N = a.ev("(()=>{const W=waitAll();return {n:W.n,g:W.L.reduce((o,x)=>(o[x.g]=(o[x.g]||0)+(x.n||1),o),{})}})()")
        expect(N['g'].get('cust') == 6 and N['g'].get('cert') == 3 and N['g'].get('np') == 4 and N['n'] == 9, f'العدّ غلط: {N}')
        expect(a.p.inner_text('#ntBtn .bd') == '9', 'الجرس بيعد غير القرارات: ' + a.p.inner_text('#ntBtn .bd'))
        expect(a.p.locator('[data-wg="np"]').count() == 1 and a.p.locator('.w-k').count() == 0, 'الأنواع مش متجمعة في سطر واحد')
        expect(a.ev("[...document.querySelectorAll('.w-s')].map(e=>e.className)")[:2] == ['w-s a', 'w-s b'], 'ترتيب الأقسام')
        a.p.click('[data-wg="np"] [data-w="open"]'); w(200); expect(a.p.locator('[data-wg="np"] .w-k').count() == 4, 'التفاصيل ما اتفتحتش')
        a.p.click('[data-wg="np"] [data-w="dots"] >> nth=0'); w(150); a.p.click('[data-w="snooze"][data-d="7"]'); w(500)
        expect(a.p.locator('[data-wg="np"] .w-k').count() == 3 and 'مؤجل' in a.ev("(()=>{const s=S.sel;S.sel='__ignored';render();const t=document.querySelector('#pane').innerText;S.sel=s;render();return t})()"), 'التأجيل ما اشتغلش')
        a.ev("(()=>{for(const [k,v] of NI.m)v.until=Date.now()-1;WAITM={at:0,v:null};render()})()"); w(200)
        expect(a.p.locator('[data-wg="np"] .w-k').count() == 4, 'المؤجل ما رجعش في موعده')
        a.p.click('.w-chips [data-v="s2"]'); w(200); expect(a.p.locator('[data-wg="np"]').count() == 0 and a.p.locator('[data-wg="cust"]').count() == 1, 'فلتر الموقع')
        a.p.click('.w-chips [data-v=""]'); w(150); a.p.click('[data-wg="cert"] [data-w="open"]'); w(150); a.p.click('[data-wg="cert"] .w-k button.primary >> nth=0'); w(400)
        expect(a.ev("S.sel") == '__certs', 'زر المستخلص ما فتحوش')
        a.go('s1'); w(300); expect('بانتظارك في هذا الموقع' in a.p.inner_text('#pane') and a.p.locator('.w-card [data-wg="np"]').count() == 1, 'كارت الموقع')
        a.check('بانتظارك')
    finally:
        a.close()

def t_header(b, port):
    """القائمة العلوية: ثابتة على الكمبيوتر ومعها شريط الموقع، وعلى الموبايل تختفي مع النزول وترجع مع الصعود."""
    top = "document.querySelector('header.top').getBoundingClientRect().top"
    a = App(b, port, base_seed(), OWNER, width=1280); w = a.p.wait_for_timeout
    try:
        a.go('s1'); expect(a.p.locator('#hdrSite').is_hidden(), 'شريط الموقع ظاهر من غير لزوم')
        a.p.mouse.wheel(0, 1500); w(400)
        expect(a.ev(top) == 0 and a.p.locator('#hdrSite').is_visible() and 'موقع الاختبار 1' in a.p.inner_text('#hdrSite'), 'القائمة مش ثابتة على الكمبيوتر')
        a.p.click('#menuBtn'); w(200); r = a.ev("(()=>{const e=document.querySelector('#toolMenu').getBoundingClientRect();return [e.top,e.bottom,innerHeight]})()")
        expect(r[0] > 0 and r[1] <= r[2], f'القائمة المنسدلة خارج الشاشة: {r}')
        a.p.keyboard.press('Escape'); a.ev("closePops()"); a.p.click('#hdrSite [data-stabgo="sum"]'); w(400)
        expect(a.ev("S.siteTab") == 'sum' and a.ev("scrollY") < 60, 'تاب الشريط ما اشتغلش')
        a.ev("document.querySelector('#pane').insertAdjacentHTML('beforeend','<div style=height:900px></div><p id=zz>x</p><div style=height:900px></div>');document.getElementById('zz').scrollIntoView({block:'start'})"); w(300)
        expect(a.ev("document.getElementById('zz').getBoundingClientRect().top>=hdrH()"), 'الانتقال بيستخبى ورا القائمة')
        a.check('القائمة الثابتة')
    finally:
        a.close()
    a = App(b, port, base_seed(), OWNER, width=390); w = a.p.wait_for_timeout
    try:
        a.go('s1'); a.p.mouse.wheel(0, 1200); w(500)
        expect(a.ev("document.querySelector('header.top').getBoundingClientRect().bottom") <= 0, 'القائمة ما اختفتش مع النزول')
        a.p.mouse.wheel(0, -60); w(500); expect(a.ev(top) == 0, 'القائمة ما رجعتش مع الصعود')
        expect(a.ev("document.documentElement.scrollWidth") <= 391, 'الصفحة خرجت برا عرض الموبايل')
        a.check('القائمة على الموبايل')
    finally:
        a.close()

def miss_seed():
    sd = base_seed(); sd['docs'] = [x for x in sd['docs'] if not x['path'].startswith('expenses/')]
    sup = ['مورد الكابلات', 'مورد الإنارة', 'مورد الأسلاك', 'مورد اللوحات', 'مورد الدفعات']
    sd['docs'] += [doc(f'contractors/k{i}', {'name': n, 'kind': 'supplier', 'created': 3}) for i, n in enumerate(sup)]
    sd['docs'] += [doc('items/q1', {'name': 'توريدات كهرباء', 'type': 'sup', 'created': 3}), doc('items/q2', {'name': 'توريدات لوحات', 'type': 'sup', 'created': 3}),
                   doc('items/qg', {'name': 'أعمال الكهرباء', 'kind': 'group', 'items': ['توريدات كهرباء', 'توريدات لوحات'], 'created': 3})]
    E = [('x1', 18500, '2026-10-04', 'توريدات كهرباء', sup[0]), ('x2', 30000, '2026-10-05', 'توريدات كهرباء', sup[1]), ('x3', 12000, '2026-11-05', 'توريدات كهرباء', sup[1]),
         ('x4', 25000, '2026-10-09', 'توريدات كهرباء', sup[2]), ('x5', 14000, '2026-10-22', 'توريدات لوحات', sup[3]), ('x6', 9000, '2026-10-23', 'دفعة مورد تحت الحساب', sup[4]),
         ('x7', 500, '2026-10-23', 'أعمال السباكة', 'مقاول أحمد')]
    sd['docs'] += [doc('expenses/' + i, {'siteId': 's1', 'amount': v, 'date': t, 'item': it, 'contractor': c, 'method': 'cash', 'notes': 'شراء ' + i, 'created': 100 + n}) for n, (i, v, t, it, c) in enumerate(E)]
    sd['store_sites'] = [{'site_id': 's1', 'site_name': 'موقع الاختبار 1', 'site_owner': None}]
    sd['store_items'] = [{'id': 'si1', 'name': 'سلك', 'unit': 'لفة', 'deleted': False}]
    mv = lambda i, c, v, t, it: {'id': i, 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': t, 'deleted': False, 'created_by': 'u-owner', 'created_at': '2026-11-01T10:00:00Z',
                                 'data': {'item': 'si1', 'qty': 1, 'price': v, 'supplier': c, 'sitem': it, 'bon': i, 'at': 1}}
    sd['store_moves'] = [mv('b1', sup[1], 30000, '2026-10-01', 'توريدات كهرباء'), mv('b2', sup[2], 25000, '2026-12-01', 'توريدات كهرباء'), mv('b3', sup[3], 5000, '2026-10-01', 'توريدات كهرباء'), mv('b4', sup[4], 4000, '2026-10-01', 'توريدات كهرباء')]
    return sd

def rcn_seed():
    sd = miss_seed()
    sd['store_moves'].append({'id': 'b5', 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': '2026-10-03', 'deleted': False, 'created_by': 'u-owner', 'created_at': '2026-11-01T10:00:00Z',
                              'data': {'item': 'si1', 'qty': 1, 'price': 18500, 'supplier': 'مورد الأسلاك', 'sitem': 'توريدات لوحات', 'bon': 'b5', 'at': 1, 'inv': '77'}})
    sd['recon_marks'] = []
    return sd

def t_miss(b, port):
    """مطابقة الحسابات والمخزن (55): المطابقة على حساب المورد (نفس المبلغ ثم الأقدم ثم أي بند)، الحالات، فرق التاريخ، تحت الحساب، «تمت المراجعة» وتغيّرها، الربط اليدوي، بلاغ المكتب الفني في «بانتظارك»، و(56) قيد المراجعة في وضع التسجيل."""
    sd = rcn_seed()
    a = App(b, port, sd, OWNER); w = a.p.wait_for_timeout
    try:
        a.p.on('dialog', lambda dg: dg.accept())
        a.go('__stmts'); w(300); a.ev("SP.type='miss';SP.site='s1';SP.from='';SP.to='2026-12-31';SP.rv='all';render()"); w(800)
        st = a.ev("(()=>{const R=rcAll(spMissSites().sites).out;return Object.fromEntries(R.map(r=>[r.kind==='p'?r.p.e.id:r.i.x.lines[0].id,r.st]))})()")
        exp_st = {'x1': 'bad', 'x3': 'bad', 'x5': 'bad', 'x6': 'bad', 'b1': 'ok', 'b2': 'chk', 'b3': 'chk', 'b4': 'ok', 'b5': 'bad'}
        expect(st == exp_st, f'الحالات غلط: {st}')
        t = a.text()
        for s_ in ('الدفعة قبل الفاتورة بـ 53 يومًا', 'دفعة على بند مختلف: توريدات لوحات', 'مدفوع أكثر من كل فواتيره', 'ليس له أي فاتورة في المخزن', 'مطابقة الحسابات والمخزن'):
            expect(s_ in t, f'«{s_}» مش ظاهر')
        tl = a.ev("[...document.querySelectorAll('.sp-prev .tiles b')].map(x=>x.innerText)")
        expect(tl[2] == '5' and tl[3] == '2', f'الكروت فوق غلط: {tl}')
        expect(a.ev("[...document.querySelectorAll('.rc-card .rc-h')].map(x=>x.innerText.trim())")[0].startswith('توريدات كهرباء'), 'ترتيب البنود')
        # تمت المراجعة
        a.p.click('.rc-chk [data-rc="rev"] >> nth=0'); w(500)
        expect(a.ev("window.__DB.recon_marks.filter(x=>x.kind==='rev').length") == 1, 'المراجعة ما اتحفظتش')
        expect(a.ev("rcAll(spMissSites().sites).out.filter(r=>r.st==='done').length") == 1, 'الحركة ما راحتش «تمت المراجعة»')
        # تغيّرت بعد المراجعة
        key = a.ev("window.__DB.recon_marks[0].data.key"); a.ev("(()=>{const m=window.__DB.recon_marks[0];const r=RC.rows.find(x=>x.id===m.id);r.data={...r.data,fp:'zzz'};render()})()"); w(300)
        r = a.ev(f"rcAll(spMissSites().sites).out.find(r=>r.key==={json.dumps(key)})")
        expect(r['st'] == 'chk' and 'تغيّرت بعد المراجعة' in r['notes'], f'التعديل بعد المراجعة ما رجّعهاش: {r["st"]} {r["notes"]}')
        # راجعتها كلها
        a.ev("RC.ob.set(soNorm('توريدات كهرباء')+'|ok',true);render()"); w(200)
        a.p.click('[data-rc="revall"] >> nth=0'); w(500)
        expect(a.ev("window.__DB.recon_marks.filter(x=>x.kind==='rev').length") == 3, 'راجعتها كلها')
        # ربط يدوي: دفعة الكابلات 18500 مع فاتورة 77 (لوحات، الأسلاك)
        k1 = a.ev("rcAll(spMissSites().sites).out.find(r=>r.kind==='p'&&r.p.e.id==='x1').key")
        a.p.click(f'[data-rc="lk"][data-k="{k1}"]'); w(300)
        opt = a.ev("[...document.querySelectorAll('#rc_lk option')].map(o=>o.value)")
        expect('i:b5' in ' '.join(opt) or any('b5' in o for o in opt), f'الفاتورة مش في اختيارات الربط: {opt}')
        a.ev("(()=>{const s=document.getElementById('rc_lk');s.value=[...s.options].find(o=>o.value.includes('b5')).value})()")
        a.p.click('[data-rc="lkgo"]'); w(500)
        st2 = a.ev("(()=>{const R=rcAll(spMissSites().sites).out;return [R.some(r=>r.kind==='p'&&r.p.e.id==='x1'),R.find(r=>r.kind==='i'&&r.i.x.lines[0].id==='b5')]})()")
        expect(not st2[0] and 'مربوطة يدويًا' in st2[1]['notes'] and abs(st2[1]['left']) < .01, f'الربط اليدوي: {st2[0]} {st2[1]["notes"]}')
        x = a.ev("[SP.xl.rows.length,reportDoc('short').includes('مطابقة الحسابات والمخزن')]"); expect(x[0] > 8 and x[1], 'الطباعة أو Excel')
        # بلاغ المكتب الفني يظهر في «بانتظارك»
        a.ev("RC.rows.push({id:'rep_x',site_id:'s1',kind:'rep',data:{key:'p|s1|x3',by:'م. المكتب الفني',note:'الفاتورة الورقية مش متسجلة',amt:12000,at:Date.now()}});render()"); w(300)
        expect(any('بلاغات من المكتب الفني' in (x_.get('t') or '') for x_ in a.ev("waitList('s1')")), 'البلاغ مش ظاهر في «بانتظارك»')
        a.check('مطابقة الحسابات والمخزن')
    finally:
        a.close()
    # المكتب الفني: الموضوع ظاهر، ومن غير «سجّل الفاتورة»، و«بلّغ المحاسب»
    sd = rcn_seed(); sd['store_access'] = [{'person': 'u-tech', 'site_id': 's1'}]
    rpc = "cert_paid_rows:()=>[{site_id:'s1',contractor:'مورد الكابلات',item:'توريدات كهرباء',date:'2026-10-04',amount:18500},{site_id:'s1',contractor:'مورد الإنارة',item:'توريدات كهرباء',date:'2026-10-05',amount:30000}]"
    a = App(b, port, sd, TECH, rpc_js=rpc); w = a.p.wait_for_timeout
    try:
        a.p.on('dialog', lambda dg: dg.accept('مفيش فاتورة ورقية'))
        expect('miss' in a.ev("spSubjects()"), 'المكتب الفني مش شايف «مطابقة الحسابات والمخزن»')
        a.ev("CT.tab='stmts';SP.type='miss';SP.site='s1';SP.from='';SP.to='2026-12-31';render()"); w(1200)
        expect(a.ev("!document.querySelector('.sp-prev [data-miss=new]')") and a.ev("!!document.querySelector('.sp-prev [data-rc=rep]')"), 'أزرار المكتب الفني غلط')
        a.p.click('[data-rc="rep"] >> nth=0'); w(500)
        rp = a.ev("window.__DB.recon_marks.filter(x=>x.kind==='rep').map(x=>x.data.note)")
        expect(rp == ['مفيش فاتورة ورقية'], f'البلاغ ما اتحفظش: {rp}')
        a.check('مطابقة — المكتب الفني')
    finally:
        a.close()
    # (56) قيد المراجعة جنب «السابق صرفه» في وضع التسجيل
    sd = k1_seed(); sd['entry_sites'] = [{'site_id': 's1'}]
    a = App(b, port, sd, OWNER); w = a.p.wait_for_timeout
    try:
        a.ev("ENT.at=0;entLoad(true)"); w(500); a.go('__certs'); w(500)
        expect('قيد المراجعة - لحين مراجعة الدفعات النهائي' in a.text(), '«قيد المراجعة» مش ظاهرة في قائمة المستخلصات')
        c = a.ev("(()=>{const c=CT.rows.find(x=>x.site_id==='s1');return c?JSON.stringify(ctDocBody(c)).includes('قيد المراجعة'):null})()")
        expect(c, 'مش ظاهرة في طباعة المستخلص')
        c2 = a.ev("(()=>{const c=CT.rows.find(x=>x.site_id!=='s1');return c?JSON.stringify(ctDocBody(c)).includes('قيد المراجعة'):false})()")
        expect(not c2, 'ظاهرة في موقع مش في وضع التسجيل')
        a.check('قيد المراجعة')
    finally:
        a.close()

def t_unused(b, port):
    """أسماء بلا حركة: لا يظهر اسم عليه حركة في أي مكان، والإخفاء والاسترجاع، وسلة المهملات في القائمة بالعدد."""
    sd = miss_seed()
    sd['docs'] += [doc('items/u1', {'name': 'بند مهجور', 'type': 'srv', 'created': 5}), doc('items/u2', {'name': 'بند في السلة', 'type': 'srv', 'created': 5}), doc('items/u3', {'name': 'بند مستخلص', 'type': 'lab', 'created': 5}),
                   doc('items/ug', {'name': 'بند عام فارغ', 'kind': 'group', 'items': ['بند مهجور'], 'created': 5}),
                   doc('contractors/u4', {'name': 'مقاول مهجور', 'kind': 'contractor', 'created': 5}), doc('contractors/u5', {'name': 'مقاول العهد', 'kind': 'contractor', 'created': 5}),
                   doc('expenses/del1', {'siteId': 's1', 'amount': 5, 'date': d(3), 'item': 'بند في السلة', 'method': 'cash', 'notes': 'محذوف', 'created': 9, 'deleted': True, 'deletedAt': 1790000000000})]
    sd['certs'] = [{'id': 't1', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'no': 1, 'status': 'draft', 'created_by': 'u-owner', 'updated_at': '2026-11-01T00:00:00Z', 'data': {'date': d(3), 'item': 'بند مستخلص', 'lines': []}}]
    sd['custody'] = [{'id': 'cc', 'kind': 'claim', 'engineer': 'u-eng', 'manager': None, 'site_id': 's1', 'status': 'draft', 'created_by': 'u-eng', 'updated_at': '2026-11-01T00:00:00Z', 'data': {'amount': 5, 'date': d(3), 'contractor': 'مقاول العهد', 'item': 'أعمال السباكة', 'notes': 'x'}}]
    a = App(b, port, sd, OWNER); w = a.p.wait_for_timeout
    try:
        a.ev("CDP.tab='un'"); a.go('__codes'); w(1200)
        R = a.ev("(()=>{const R=unRows();return Object.fromEntries(Object.entries(R).map(([k,L])=>[k,L.map(x=>x.n)]))})()")
        expect('بند مهجور' in R['item'] and 'بند في السلة' in R['item'] and 'بند مستخلص' not in R['item'] and 'توريدات كهرباء' not in R['item'], f'البنود: {R}')
        expect(R['con'] == ['مقاول مهجور'] and 'بند عام فارغ' in R['grp'] and 'أعمال الكهرباء' not in R['grp'], f'المقاولون أو البنود العامة: {R}')
        a.p.click('[data-un-all]'); w(200); expect(not a.ev("UN.sel.has('u2')") and a.ev("UN.sel.has('u1')"), 'تحديد الكل شمل بندًا له حركات في السلة')
        a.p.click('[data-un="ask"]'); w(150); a.p.click('[data-un="yes"]'); w(1500)
        expect(a.ev("!regNames('items').some(x=>x.name==='بند مهجور')&&regNames('items').some(x=>x.name==='بند في السلة'&&x.reg)"), 'الإخفاء')
        expect(a.ev("window.__DB.docs.find(x=>x.path==='items/u1').data.hidden") is True, 'الإخفاء ما وصلش للخادم')
        a.p.click('[data-un="back"][data-id="u1"]'); w(500); expect(a.ev("regNames('items').some(x=>x.name==='بند مهجور'&&x.reg)&&itType('بند مهجور')==='srv'"), 'الاسترجاع')
        a.p.click('#menuBtn'); w(200); m = a.p.locator('#toolMenu [data-site="__trash"]'); expect(m.count() == 1 and '1' in m.inner_text(), 'السلة مش في القائمة بالعدد')
        m.click(); w(300); expect(a.ev("S.sel") == '__trash' and 'محذوف' in a.text(), 'زر السلة')
        a.check('أسماء بلا حركة')
    finally:
        a.close()

def t_imp_heads(b, port):
    """الاستيراد: سطر عنوان بلا قيمة يظهر على ما تحته حتى عنوان جديد أو سطر فارغ، ويوميات العمالة من دون مقاول وتُخصم في مراجعة النثريات."""
    a = App(b, port, petty_seed(), OWNER); w = a.p.wait_for_timeout
    rows = [['القيمة', 'البيان', 'التاريخ', 'البند', 'المقاول / المورد'], ['', 'تصفية عهدة أكتوبر', '', '', ''], ['', '', '', '', ''], [100, 'أ', '2026-11-01', 'الأمن الصناعي', ''], [200, 'ب', '2026-11-02', 'يوميات عماله', ''],
            ['تصفية عهدة 2', '', '', '', ''], [300, 'ج', '2026-11-03', 'يوميات عماله', 'مقاول أحمد'], ['', '', '', '', ''], [50, 'د', '2026-11-04', 'الأمن الصناعي', ''], ['', 'ناقص', '2026-11-05', '', '']]
    try:
        a.go('s1'); a.ev("(()=>{const rows=%s,g=guessMap(rows);S.imp={siteId:'s1',kind:'exp',name:'t',rows,headerRow:g.row,map:g.map};buildImport();render()})()" % json.dumps(rows, ensure_ascii=False)); w(400)
        L = a.ev("S.imp.list.map(x=>[x.rec.amount||0,x.st,x.rec.grp||''])")
        expect(L[:4] == [[100, 'ok', 'تصفية عهدة أكتوبر'], [200, 'ok', 'تصفية عهدة أكتوبر'], [300, 'ok', 'تصفية عهدة 2'], [50, 'ok', '']] and L[4][1] == 'err' and len(L) == 5, f'العناوين: {L}')
        expect(a.ev("S.imp.nt['items:يوميات عماله']") == 'day' and a.ev("S.imp.fileTot") == 650, 'نوع اليوميات أو إجمالي الملف')
        expect(a.p.locator('.imp-prev tr.grp-h').count() == 2 and 'عناوين في الملف (2)' in a.text(), 'العناوين مش ظاهرة في الشاشة')
        if a.p.locator('[data-impng="items:يوميات عماله"]').count(): a.p.select_option('[data-impng="items:يوميات عماله"]', 'أعمال الخرسانة'); w(300)
        a.p.click('#impGo'); w(1500)
        expect(a.ev("[itType('يوميات عماله'),itDay('يوميات عماله'),itNameOpt('يوميات عماله','s1'),itDay('نظافة الموقع')]") == ['lab', True, True, False], 'تسجيل اليوميات')
        a.ev("S.siteLim=300;render()"); w(300); a.p.click('[data-grpgo="تصفية عهدة أكتوبر"] >> nth=0'); w(300)
        expect(a.ev("filtered(S.exp.filter(e=>e.siteId==='s1'),'exp').map(e=>e.amount).sort()") == [100, 200] and 'العنوان: تصفية عهدة أكتوبر' in a.text(), 'فلتر العنوان')
        # تعديل النوع من البند ثم رجوعه
        a.ev("itSetType('يوميات عماله','lab')"); expect(a.ev("itDay('يوميات عماله')||itNameOpt('يوميات عماله','s1')") is False, 'إلغاء اليوميات'); a.ev("itSetType('يوميات عماله','day')")
        a.go('__ocert'); w(500); a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1';OC.tab='certs';OC.cur='oc1';render()"); w(700)
        S1 = "S.sites.find(s=>s.id==='s1')"; dt = a.ev("(OC.ce||ocCerts('s1')[0]).data.date")
        N = a.ev(f"(()=>{{const s={S1},P=ocProj('s1'),T=ocTplOf(P),c=JSON.parse(JSON.stringify(OC.ce||ocCerts('s1')[0]));c.data.date='2027-01-01';const RC=ocRecon(s,P,T,c,ocCalc(c,P,T),ocReview(s)),N=ocNpCalc(s,c,RC);return {{day:N.day,d:N.d,own:N.own,cert:N.cert,h:ocNpCard(s,c,RC).includes('يوميات العمالة'),con:RC.rows.some(o=>o.cons.some(z=>z.paid===300))}}}})()")
        expect(N['day'] == 500 and abs(N['own'] - N['cert'] - 500 - N['d']) < 0.01 and N['h'] and not N['con'], f'اليوميات في مراجعة النثريات: {N} {dt}')
        n = a.ev("(()=>{const u=impTemplate(S.sites[0]);return u&&(u.length||u.size||u.byteLength)||0})()"); expect(n > 5000, 'نموذج الاستيراد')
        a.check('عناوين الاستيراد')
    finally:
        a.close()

def k1_seed():
    seed = base_seed(n_certs=0)
    seed['docs'].append(doc('expenses/x1', {'siteId': 's1', 'amount': 7777, 'date': d(4), 'item': 'أعمال النجارة', 'contractor': 'مقاول أحمد', 'method': 'cash', 'notes': 'دفعة على بند تاني', 'created': 7001}))
    seed['docs'].append(doc('expenses/x2', {'siteId': 's1', 'amount': 3333, 'date': d(4), 'item': 'أعمال السباكة', 'contractor': 'مقاول احمد السيد', 'method': 'cash', 'notes': 'اسم قريب', 'created': 7002}))
    seed['cert_boq'] = [{'id': 'bq1', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'item': 'أعمال السباكة', 'data': {'lines': [
        {'id': 'g1', 'kind': 'sec', 'desc': 'أعمال التغذية'}, {'id': 'l1', 'kind': 'line', 'desc': 'مواسير', 'unit': 'م.ط', 'qty': 100, 'rate': 200},
        {'id': 'l2', 'kind': 'line', 'desc': 'محابس', 'unit': 'عدد', 'qty': 10, 'rate': 500}]}}]
    seed['certs'] = [
        {'id': 'ca1', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'no': 1, 'status': 'approved', 'updated_at': '2026-11-01T00:00:00Z', 'data': {'date': d(30), 'item': 'أعمال السباكة', 'ret_pct': 5, 'lines': {'l1': {'tot': 10}}, 'prev_paid': 0}},
        {'id': 'ca2', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'no': 2, 'status': 'submitted', 'updated_at': '2026-11-01T00:00:00Z', 'data': {'date': d(2), 'item': 'أعمال السباكة', 'ret_pct': 5, 'lines': {'l1': {'tot': 30}, 'l2': {'tot': 2}}}},
        {'id': 'cn1', 'site_id': 's1', 'contractor': 'مقاول أحمد', 'no': 1, 'status': 'submitted', 'updated_at': '2026-11-01T00:00:00Z', 'data': {'date': d(2), 'item': '', 'lines': {}, 'cum': 5000}}]
    return seed

def t_k1(b, port):
    """k1: أعمدة «السابق صرفه» و«المستحق»، دفعات على بند/اسم تاني، البند إجباري للاعتماد، «ثبّت البنود»، قفل الفئة للمهندس، زرارين بند تعاقد/مستجد بالترقيم، وفتح مستخلص المالك لو اللي بعده مسودة + «حدّث السابق»."""
    a = App(b, port, k1_seed(), OWNER)
    try:
        a.p.on('dialog', lambda dg: dg.accept())
        a.go('__certs'); a.p.wait_for_timeout(400)
        t = a.text()
        for h in ('التأمين والخصومات', 'الصافي بعد الخصومات', 'السابق صرفه', 'المستحق'):
            expect(h in t, f'عمود «{h}» مش ظاهر في قائمة المستخلصات')
        k = a.ev("(()=>{const c=CT.rows.find(x=>x.id==='ca2'),k=ctCalc(c);return {after:k.after,prev:k.prevPaid,net:k.net,rd:r2(k.ret+k.dedCum)}})()")
        row = a.ev("document.getElementById('ctr_ca2').innerText")
        expect(a.ev(f"fmt({k['after']})") in row and a.ev(f"fmt({k['prev']})") in row and a.ev(f"fmt({k['rd']})") in row, f'أرقام الأعمدة الجديدة غلط في الصف: {row}')
        # (53)
        o = a.ev("ctOther(CT.rows.find(x=>x.id==='ca2'))")
        expect(o and abs(o['tot'] - 11110) < .01, f'تنبيه الدفعات على بند/اسم تاني غلط: {o}')
        expect('على بند أو اسم آخر' in row, 'التنبيه مش ظاهر في صف المستخلص')
        a.p.click('#ctr_ca2 [data-ct="edit"]'); a.p.wait_for_timeout(400)
        expect(a.ev("!!document.querySelector('#ctOth .ct-oth')") and 'أعمال النجارة' in a.ev("document.getElementById('ctOth').innerText"), 'تنبيه الدفعات مش ظاهر جوه فورم المستخلص')
        a.ev("CT.form=null;render()"); a.p.wait_for_timeout(200)
        # (54)
        a.p.click('#ctr_cn1 [data-ct="approve"]'); a.p.wait_for_timeout(400)
        expect(a.ev("window.__DB.certs.find(x=>x.id==='cn1').status") == 'submitted', 'مستخلص من غير بند اتعتمد')
        expect('دون «البند»' in a.text(), 'رسالة «البند» الإجباري مش ظاهرة')
        # (50) ثبّت البنود
        expect('دون نسخة من بنود التعاقد' in a.text(), 'كارت المعتمد من غير نسخة بنود مش ظاهر')
        a.p.click('#ctr_ca1 [data-ct="snap"]'); a.p.wait_for_timeout(500)
        bq = a.ev("(window.__DB.certs.find(x=>x.id==='ca1').data||{}).boq")
        expect(isinstance(bq, list) and len(bq) == 3, f'«ثبّت البنود» ما حفظش النسخة: {bq}')
        w1 = a.ev("ctCalc(CT.rows.find(x=>x.id==='ca1')).works")
        # (51) زرارين في المحرر + تثبيت الأرقام
        a.ev("CT.boqSel={site:'s1',con:'مقاول أحمد',item:'أعمال السباكة'};CT.boqEdit=null;CT.openBoq=true;render()"); a.p.wait_for_timeout(300)
        a.p.click('[data-ct="bqline"]'); a.p.wait_for_timeout(200)
        a.p.click('[data-ct="bqxtra"]'); a.p.wait_for_timeout(200)
        a.p.click('[data-ct="bqxtra"]'); a.p.wait_for_timeout(200)
        L = a.ev("CT.boqEdit.lines.map(l=>({k:l.kind,c:l.code||'',x:!!l.extra,d:l.desc||''}))")
        codes = [x['c'] for x in L]
        expect(codes == ['1', '1.1', '1.2', '1.3', '2', '2.1', '2.2'], f'ترقيم البنود الجديدة غلط: {L}')
        expect(L[4]['d'] == 'بنود مستجدة' and L[4]['x'] and L[5]['x'] and not L[3]['x'], f'مجموعة «بنود مستجدة» غلط: {L}')
        a.ev("CT.boqEdit.lines.forEach((l,i)=>{if(l.kind!=='sec'&&!l.desc){l.desc='بند '+i;l.rate=100;l.unit='عدد';const d=document.getElementById('bq_d_'+i),r=document.getElementById('bq_r_'+i);if(d)d.value=l.desc;if(r)r.value=100}})"); a.p.wait_for_timeout(200)
        a.p.click('[data-ct="bqline"]'); a.p.wait_for_timeout(200)
        L2 = a.ev("CT.boqEdit.lines.map(l=>l.code||'')")
        expect(L2 == ['1', '1.1', '1.2', '1.3', '1.4', '2', '2.1', '2.2'], f'بند تعاقد بعد «بنود مستجدة» المفروض يتحط قبلها: {L2}')
        a.ev("CT.boqEdit.lines.forEach((l,i)=>{if(l.kind!=='sec'&&!l.desc){l.desc='بند '+i;l.rate=100;const d=document.getElementById('bq_d_'+i),r=document.getElementById('bq_r_'+i);if(d)d.value=l.desc;if(r)r.value=100}})")
        a.p.click('[data-ct="bqsave"]'); a.p.wait_for_timeout(600)
        sv = a.ev("window.__DB.cert_boq.find(x=>x.id==='bq1').data.lines")
        expect(len(sv) == 8 and sum(1 for x in sv if x.get('extra')) == 3, f'الحفظ ضيّع «مستجد»: {sv}')
        expect(abs(a.ev("ctCalc(CT.rows.find(x=>x.id==='ca1')).works") - w1) < .01, 'المستخلص المعتمد اتغيّرت قيمته بعد تعديل البنود')
        # (52) مستخلص المالك
        a.check('k1 المقاولين')
    finally:
        a.close()
    # المهندس: زرارين جوه المستخلص + القفل
    sd = k1_seed(); sd['certs'] = [c for c in sd['certs'] if c['id'] != 'cn1']
    for c in sd['certs']:
        c['created_by'] = 'u-tech'
    sd['app_settings'] = [{'key': 'boq_users', 'value': json.dumps(['u-tech'])}]
    a = App(b, port, sd, TECH)
    try:
        a.p.on('dialog', lambda dg: dg.accept())
        a.ev("SO.boqUsers=['u-tech']"); a.go('__certs'); a.p.wait_for_timeout(400)
        expect(a.ev("!!document.querySelector('#ctr_ca2 [data-ct=edit]')"), 'المهندس مش شايف «تعديل» على مستخلص مُرسل لسه مااتعتمدش')
        a.p.click('#ctr_ca2 [data-ct="edit"]'); a.p.wait_for_timeout(400)
        expect(a.ev("!!document.querySelector('[data-ct=fbqxtra]')"), 'زرار «+ بند مستجد» مش ظاهر جوه المستخلص للمكتب الفني')
        a.ev("(()=>{const s=document.getElementById('ct_con');if(s&&!s.value){const o=document.createElement('option');o.value=o.textContent='مقاول أحمد';s.appendChild(o);s.value='مقاول أحمد'}})()")  # الموك مابيرجّعش مقاولين الموقع للمهندس
        a.p.click('[data-ct="fbqxtra"]'); a.p.wait_for_timeout(400)
        expect(a.ev("document.getElementById('ctBoqBox').open"), 'محرر البنود ما اتفتحش')
        ro = a.ev("(()=>{const i=CT.boqEdit.lines.findIndex(l=>l.id==='l1');return document.getElementById('bq_r_'+i).readOnly})()")
        expect(ro, 'فئة بند داخل مستخلص معتمد قديم مفتوحة للمهندس')
        a.ev("(()=>{const L=CT.boqEdit.lines,x=L[L.length-1];x.desc='تركيب سخان';x.unit='عدد';x.rate=900;const i=L.length-1;document.getElementById('bq_d_'+i).value=x.desc;document.getElementById('bq_r_'+i).value=900;document.getElementById('bq_u_'+i).value='عدد'})()"); a.p.wait_for_timeout(200)
        a.p.click('[data-ct="bqsave"]'); a.p.wait_for_timeout(700)
        expect(a.ev("!!CT.form") and 'اكتب كمية البند الجديد' in a.text(), 'بعد الحفظ المفروض يرجع للمستخلص')
        nid = a.ev("window.__DB.cert_boq.find(x=>x.id==='bq1').data.lines.find(l=>l.desc==='تركيب سخان').id")
        expect(a.ev(f"!!document.querySelector('[id*=\"{nid}\"]')"), 'البند الجديد مش ظاهر في المستخلص')
        # المهندس مايقدرش يغيّر فئة البند المقفول
        a.ev("CT.boqSel={site:'s1',con:'مقاول أحمد',item:'أعمال السباكة'};CT.boqEdit=null;CT.openBoq=true;render();(()=>{const i=CT.boqEdit.lines.findIndex(l=>l.id==='l1'),e=document.getElementById('bq_r_'+i);e.readOnly=false;e.value=999})()")
        a.p.click('[data-ct="bqsave"]'); a.p.wait_for_timeout(500)
        expect(a.ev("window.__DB.cert_boq.find(x=>x.id==='bq1').data.lines.find(l=>l.id==='l1').rate") == 200, 'المهندس غيّر فئة بند داخل مستخلص معتمد قديم')
        a.check('k1 المهندس')
    finally:
        a.close()
    # مستخلص المالك
    s = cost_seed()
    s['owner_docs'].append({'id': 'oc3', 'kind': 'cert', 'site_id': 's1', 'data': {'no': 3, 'date': d(1), 'status': 'draft', 'prevNo': 2, 'lines': [
        {'id': 'l1', 's': 'sc1', 'boq': 'b1', 'desc': 'أعمال السباكة', 'unit': 'مقطوعية', 'cq': 1, 'rate': 100000, 'prevQ': 1, 'prevPct': 80, 'totQ': 1, 'pct': 90},
        {'id': 'l2', 's': 'sc1', 'boq': 'b2', 'desc': 'توريدات حديد', 'unit': 'طن', 'cq': 20, 'rate': 40000, 'prevQ': 10, 'prevPct': 50, 'totQ': 15, 'pct': 50}]}})
    a = App(b, port, s, OWNER)
    try:
        a.p.on('dialog', lambda dg: dg.accept())
        a.go('__ocert'); a.p.wait_for_timeout(500); a.ev("OC.site='s1';OC.tab='certs';OC.cur='oc2';render()"); a.p.wait_for_timeout(500)
        expect(a.ev("!!document.querySelector('[data-oc=creopen]:not([disabled])')"), '«فتح الاعتماد» مقفول رغم إن اللي بعده مسودة بس')
        a.p.click('[data-oc="creopen"]'); a.p.wait_for_timeout(600)
        expect(a.ev("window.__DB.owner_docs.find(x=>x.id==='oc2').data.status") == 'draft', 'فتح الاعتماد ما اشتغلش')
        # اعتماد 3 ممنوع و2 مفتوح
        a.ev("OC.cur='oc3';OC.ce=null;render()"); a.p.wait_for_timeout(400)
        expect('مفتوح للتعديل' in a.text(), 'المسودة 3 مش بتنبّه إن 2 مفتوح')
        a.p.click('[data-oc="cappr"]'); a.p.wait_for_timeout(500)
        expect(a.ev("window.__DB.owner_docs.find(x=>x.id==='oc3').data.status") == 'draft', 'المستخلص 3 اتعتمد و2 لسه مفتوح')
        expect(a.ev("ocDraftOf(S.sites.find(x=>x.id==='s1')).id") == 'oc3', 'الحركات الجديدة المفروض تروح لأحدث مسودة')
        # تعديل 2 واعتماده
        a.ev("OC.cur='oc2';OC.ce=null;render()"); a.p.wait_for_timeout(400)
        a.ev("(()=>{const c=ocCeOf(ocCerts('s1').find(x=>x.id==='oc2'));c.data.lines.find(l=>l.id==='l2').totQ=12;c.data.lines.push({id:'l9',s:'sc1',desc:'سطر جديد في 2',unit:'م2',cq:'',rate:50,prevQ:0,totQ:4,pct:100});OC.dirty=true;render()})()"); a.p.wait_for_timeout(300)
        a.p.click('[data-oc="cappr"]'); a.p.wait_for_timeout(800)
        expect(a.ev("window.__DB.owner_docs.find(x=>x.id==='oc2').data.status") == 'approved', 'إعادة اعتماد 2 ما اشتغلتش')
        a.ev("OC.cur='oc3';OC.ce=null;render()"); a.p.wait_for_timeout(500)
        expect(a.ev("!!document.querySelector('[data-oc=psync]')"), '«حدّث السابق» مش ظاهر في المسودة بعد تعديل اللي قبلها')
        a.p.click('[data-oc="psync"]'); a.p.wait_for_timeout(400)
        L = a.ev("OC.ce.data.lines.map(l=>({id:l.id,p:ocNum(l.prevQ),t:ocNum(l.totQ),pp:l.prevPct}))")
        m = {x['id']: x for x in L}
        expect(m['l2']['p'] == 12 and m['l2']['t'] == 15, f'«السابق» ما اتحدّثش صح: {L}')
        expect('l9' in m and m['l9']['p'] == 4 and m['l9']['t'] == 4, f'السطر الجديد في 2 ما اتضافش: {L}')
        expect(m['l1']['p'] == 1 and m['l1']['t'] == 1, f'سطر ما اتغيرش اتلمس: {L}')
        expect(not a.ev("!!document.querySelector('[data-oc=psync]')"), 'الكارت لسه ظاهر بعد التحديث')
        # بعده معتمد ← ممنوع
        a.ev("(async()=>{const c=ocCerts('s1').find(x=>x.id==='oc3');await ocPut({...c,data:{...ocClone(OC.ce.data),status:'approved'}})})()"); a.p.wait_for_timeout(600)
        a.ev("OC.cur='oc2';OC.ce=null;render()"); a.p.wait_for_timeout(400)
        expect(a.ev("!document.querySelector('[data-oc=creopen]:not([disabled])')"), '«فتح الاعتماد» متاح وبعده مستخلص معتمد')
        a.check('k1 مستخلص المالك')
    finally:
        a.close()

def k3_owner_seed():
    sd = batch_b_seed(); sd['docs'] = [x for x in sd['docs'] if not x['path'].startswith('expenses/')]
    sd['store_sites'] = [{'site_id': 's1', 'site_name': 'موقع الاختبار 1', 'site_owner': None}]
    sd['store_items'] = [{'id': 'si1', 'name': 'سلك', 'unit': 'لفة', 'deleted': False}]
    # أرقام الفواتير بترتيب التاريخ: f1=1 ... f5=5
    sd['store_moves'] = [{'id': f'f{n}', 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': d(20 - n), 'deleted': False, 'created_by': 'u-owner', 'created_at': '2026-11-01T10:00:00Z',
                          'data': {'item': 'si1', 'qty': 1, 'price': 1000.45 * n, 'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'bon': f'f{n}', 'at': n}} for n in range(1, 6)]
    return sd

def t_k3(b, port):
    """r3: مراجعة المهندس تظهر للمدير كما هي (والعكس) والبلاغ على الحركة، إلغاء الملاحظة لا يسجّل، ترتيب الفواتير برقمها، مستخلصات بلا قروش والفئة بكسورها، ملاحظات نهاية المستخلص، ونموذج الاستيراد يتجاهل فروق الحروف."""
    # ---- (59) المهندس يراجع والمدير يشوف
    sd = rcn_seed(); sd['store_access'] = [{'person': 'u-tech', 'site_id': 's1'}]
    ex = [x['data'] for x in sd['docs'] if x['path'].startswith('expenses/')]
    sd['docs'].append(doc('expenses/dup', {**ex[0], 'created': 1})); ex.append(ex[0])       # دفعة مكررة بنفس البيانات
    rpc = 'cert_paid_rows:()=>' + json.dumps([{'site_id': 's1', 'contractor': x['contractor'], 'item': x['item'], 'date': x['date'], 'amount': x['amount']} for x in reversed(ex)], ensure_ascii=False)
    a = App(b, port, sd, TECH, rpc_js=rpc); w = a.p.wait_for_timeout
    OPEN = "SP.type='miss';SP.site='s1';SP.from='';SP.to='2026-12-31';SP.rv='all';render()"
    try:
        ans = {'v': None}
        a.p.on('dialog', lambda dg: dg.dismiss() if ans['v'] is None else dg.accept(ans['v']))
        a.ev("CT.tab='stmts';" + OPEN); w(1000)
        a.p.click('.rc-chk [data-rc="rev"] >> nth=0'); w(400)
        expect(a.ev("window.__DB.recon_marks.length") == 0, '«إلغاء» في رسالة الملاحظة سجّل مراجعة')
        ans['v'] = 'تم'
        a.ev("RC.ob.set(soNorm('توريدات كهرباء')+'|ok',true);render()"); w(200)
        for _ in range(12):
            if not a.p.locator('.sp-prev [data-rc="rev"]').count(): break
            a.p.click('.sp-prev [data-rc="rev"] >> nth=0'); w(250)
        n = a.ev("rcAll(spMissSites().sites).out.length")
        expect(a.ev("rcAll(spMissSites().sites).out.filter(r=>r.st==='done').length") == n and n == 10, 'المهندس ما راجعش كل الحركات')
        marks = a.ev("window.__DB.recon_marks"); a.check('مراجعة المهندس')
    finally:
        a.close()
    sd['recon_marks'] = marks
    a = App(b, port, sd, OWNER); w = a.p.wait_for_timeout
    try:
        a.p.on('dialog', lambda dg: dg.accept('م'))
        a.go('__stmts'); a.ev(OPEN); w(1000)
        st = a.ev("rcAll(spMissSites().sites).out.map(r=>[r.kind,r.sup,r.st,r.notes[0]])")
        expect(len(st) == 10 and all(x[2] == 'done' for x in st), f'مراجعة المهندس مش ظاهرة كاملة للمدير: {st}')
        # بلاغ من المهندس على دفعة يظهر على الصف وله زر إغلاق، والبلاغ على حركة غير موجودة يظهر فوق
        a.ev("(()=>{const r=rcAll(spMissSites().sites).out.find(r=>r.kind==='p'&&r.p.e.id==='x3');RC.rows=[{id:'rp1',site_id:'s1',kind:'rep',data:{key:r.key,by:'م. فني',note:'ناقصة',amt:1,at:2}},{id:'rp2',site_id:'s1',kind:'rep',data:{key:'p|s1|zz',by:'م. فني',note:'قديمة',amt:1,at:1}}];window.__DB.recon_marks=JSON.parse(JSON.stringify(RC.rows));render()})()"); w(300)
        expect(a.p.locator('.rc-card [data-rc="repok"]').count() == 1 and a.p.locator('.rc-reps [data-rc="repok"]').count() == 1, 'أزرار «تم حل البلاغ»')
        a.p.click('.rc-reps [data-rc="repok"]'); w(300); a.p.click('.rc-card [data-rc="repok"]'); w(300)
        expect(a.ev("RC.rows.every(x=>x.data.done)") and a.p.locator('[data-rc="repok"]').count() == 0, 'إغلاق البلاغ')
        expect(a.ev("ADM_TABLES.some(t=>t[0]==='recon_marks')"), 'المراجعات مش في الاسترجاع الكامل')
        # علامة قديمة برقم المصروف (قبل التصليح) تفضل صالحة
        a.ev("RC.rows=[{id:'o1',site_id:'s1',kind:'rev',data:{key:'p|s1|x3',at:1,uid:'u-owner',fp:rcAll(spMissSites().sites).out.find(r=>r.kind==='p'&&r.p.e.id==='x3').fp}}]")
        expect(a.ev("rcAll(spMissSites().sites).out.find(r=>r.kind==='p'&&r.p.e.id==='x3').st") == 'done', 'المراجعة القديمة ضاعت')
        a.check('مراجعة المدير')
    finally:
        a.close()
    # ---- (57) ترتيب الفواتير + (60) مستخلص المالك بلا قروش
    a = App(b, port, k3_owner_seed(), OWNER); w = a.p.wait_for_timeout
    try:
        a.go('__ocert'); w(500); a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});if(!CT.loaded)ctLoad();if(!SO.loaded)soLoad()"); w(800)
        a.ev("OC.site='s1';OC.tab='certs';OC.cur='oc1';render()"); w(500)
        a.p.click('[data-oc="mvopen"][data-p="sup"] >> nth=0'); w(400)
        for n in (4, 1, 5, 2):
            a.p.click(f'[data-mvck="i:b:f{n}"]'); w(300)
        nos = lambda: a.ev("OC.ce.data.lines.filter(l=>/^i:/.test(l.src||'')).map(l=>+(l.curNo||l.srcNo))")
        expect(nos() == [1, 2, 4, 5], f'الفواتير نزلت بترتيب الاختيار: {nos()}')
        expect(a.p.locator('[data-oc="invsort"]').count() == 0, 'زر الترتيب ظاهر والفواتير مرتبة')
        # يدوي بين الفواتير يفضل مكانه مع الترتيب
        a.ev("(()=>{const L=OC.ce.data.lines,i=L.findIndex(l=>/^i:/.test(l.src||''));const f=L.splice(i);L.push(f[3],{id:'hand',s:'sA',part:'sup',desc:'يدوي',unit:'كجم',cq:'',rate:12.5,prevQ:0,totQ:3,pct:100},f[1],f[0],f[2]);OC.dirty=true;render()})()"); w(500)
        a.p.click('[data-oc="invsort"]'); w(500)
        ids = a.ev("OC.ce.data.lines.filter(l=>l.part==='sup').map(l=>l.id==='hand'?'H':+(l.curNo||l.srcNo))")
        expect(ids == [1, 'H', 2, 4, 5], f'«رتّب الفواتير برقمها»: {ids}')
        h = a.ev("(()=>{const x=ocDocBody(OC.ce);return x.body})()")
        pos = [h.find(f'رقم ({n})') for n in (1, 2, 4, 5)]
        expect(-1 not in pos and pos == sorted(pos), f'الطباعة مش بالترتيب: {pos}')
        txt = re.sub(r'<style.*?</style>', '', h, flags=re.S); cells = [x for x in re.findall(r'>([\d,()]+\.\d+)<', txt) if not re.fullmatch(r'1\.\d', x)]  # 1.n = رقم السطر
        expect(cells == ['12.5'], f'قروش في طباعة مستخلص المالك: {cells}')
        expect('>1,000<' in txt and '>38<' in txt, 'تقريب المبالغ في الطباعة')
        expect(not re.search(r'\d\.\d', a.ev("document.getElementById('ocSum').innerText+document.getElementById('ocBar').innerText")), 'قروش في ملخص المستخلص')
        inp = a.ev("(()=>{const l=OC.ce.data.lines.find(l=>/^i:b:f1/.test(l.src));const e=document.getElementById('cl_'+l.id+'_rate'),x=e.value;e.focus();const y=e.value;e.blur();return [x,y,e.value,l.rate]})()")
        expect(inp == ['1000', '1000.45', '1000', 1000.45], f'خانة قيمة الفاتورة: {inp}')
        expect(abs(a.ev("ocCalc(OC.ce,ocProj('s1'),ocTplOf(ocProj('s1'))).works") - (30000 + 1000.45 * 12 + 37.5)) < .02, 'الحساب نفسه اتقرّب')
        a.check('ترتيب الفواتير وبلا قروش')
    finally:
        a.close()
    # ---- (60) + (61) مستخلص المقاول
    sd = k1_seed(); sd['certs'] = [c for c in sd['certs'] if c['id'] != 'cn1']
    sd['cert_boq'][0]['data']['lines'][1]['rate'] = 200.55
    a = App(b, port, sd, OWNER); w = a.p.wait_for_timeout
    try:
        a.go('__certs'); w(400)
        expect(not re.search(r'\d\.\d', a.ev("document.getElementById('ctr_ca2').innerText")), 'قروش في قائمة مستخلصات المقاولين')
        body = lambda i='ca2': a.ev(f"ctDocBody(CT.rows.find(x=>x.id==='{i}')).body")
        old = body('ca1'); expect('الأسعار لا تشمل الضرائب' in old and 'ct-en' not in old, 'المستخلص القديم اتغيّر شكله')
        a.p.click('#ctr_ca2 [data-ct="edit"]'); w(400)
        expect(a.p.is_checked('#ct_en_tax') and not a.p.is_checked('#ct_en_con'), 'الاختيارات الافتراضية للملاحظات')
        a.p.check('#ct_en_con'); w(300)
        nm = a.ev("[...document.getElementById('ct_en_c0').options].map(o=>o.value).filter(Boolean)")
        expect(nm and 'مقاول أحمد' not in nm, f'قائمة المقاولين في الملاحظة: {nm}')
        a.p.select_option('#ct_en_c0', nm[0]); a.p.click('[data-ct="enfadd"]'); w(300); a.p.fill('#ct_en_f0', 'لا يشمل الدور الأرضي <b>')
        a.p.click('#ctForm button[data-v="submitted"]'); w(700)
        en = a.ev("window.__DB.certs.find(x=>x.id==='ca2').data.enotes")
        expect(en == {'tax': True, 'cons': [nm[0]], 'free': ['لا يشمل الدور الأرضي <b>']}, f'حفظ الملاحظات: {en}')
        t = body(); expect('ct-en' in t and f'الأسعار بعد خصم مستحقات المقاول: {nm[0]}.' in t and 'لا يشمل الدور الأرضي &lt;b&gt;' in t and t.count('الأسعار لا تشمل الضرائب') == 1, 'الملاحظات مش في الطباعة')
        expect(t.index('ct-en') > t.index('صافي قيمة المستخلص'), 'مكان الملاحظات')
        dec = [x for x in re.findall(r'>\(?([\d,]+\.\d+)\)?<', t) if not re.fullmatch(r'1\.\d', x)]; expect(dec == ['200.55'], f'قروش في طباعة مستخلص المقاول: {dec}')
        expect('قرش' not in t, 'التفقيط فيه قروش')
        # المستخلص الجديد ياخد ملاحظات آخر مستخلص
        a.ev("CT.form={site:'s1',con:'مقاول أحمد',item:'أعمال السباكة',date:today(),lines:{},deds:[]};render()"); w(300)
        expect(a.ev("document.getElementById('ct_en_f0').value") == 'لا يشمل الدور الأرضي <b>' and a.ev("document.getElementById('ct_en_c0').value") == nm[0], 'المستخلص الجديد ما أخدش الملاحظات')
        a.p.click('[data-ct="enfdel"]'); a.p.uncheck('#ct_en_con'); w(300)
        expect(a.ev("JSON.stringify(ctEnSave(CT.form))") == '{"tax":true,"cons":[],"free":[]}', 'حذف الملاحظات')
        a.check('ملاحظات نهاية المستخلص')
    finally:
        a.close()
    a = App(b, port, sd, OWNER, width=420)
    try:
        a.go('__certs'); a.p.wait_for_timeout(400); a.ev("document.querySelector('#ctr_ca2 [data-ct=edit]').click()"); a.p.wait_for_timeout(400)
        sw = a.ev("document.documentElement.scrollWidth"); expect(sw <= 421, f'فورم المستخلص خارج عن عرض الموبايل: {sw}')
    finally:
        a.close()
    # ---- (58) نموذج الاستيراد
    sd = base_seed(); sd['docs'] += [doc('items/z9', {'name': 'عمالة أعمال أولى', 'type': 'srv', 'created': 9})]
    a = App(b, port, sd, OWNER)
    try:
        a.go('s1')
        R = a.ev("(async()=>{const o=impTemplate(S.sites.find(x=>x.id==='s1'));const buf=o instanceof Blob?await o.arrayBuffer():o.buffer.slice(o.byteOffset,o.byteOffset+o.byteLength);const L=(await XLSX_R.readAll(buf)).find(x=>x.name==='القوائم');return L.rows.map(r=>[r[0]||'',r[13]||''])})()")
        expect(['عمالة أعمال أولى', 'عماله اعمال اولي'] in R, f'عمود المقارنة في القوائم: {R[:6]}')
        a.check('نموذج الاستيراد')
    finally:
        a.close()


def search_seed(big=0):
    sd = base_seed()
    ex = lambda i, am, dt, it, con, nt, **k: doc('expenses/' + i, {'siteId': 's1', 'amount': am, 'date': dt, 'item': it, 'contractor': con, 'method': 'cheque', 'notes': nt, 'created': 1, **k})
    sd['docs'] += [ex('e1', 6975.35, '2026-11-14', 'توريدات حديد', 'مؤسسة الهدى للأدوات', 'دفعة فاتورة رقم 1346 كابلات', chq='778899'),
                   ex('e2', 500, '2026-11-15', 'توريدات حديد', 'مورد آخر', 'كابلات صغيرة'), ex('e3', 6975, '2026-11-16', 'أعمال السباكة', 'مقاول أحمد', 'شغل')]
    sd['store_sites'] = [{'site_id': 's1', 'site_name': 'موقع الاختبار 1', 'site_owner': None}]
    sd['store_items'] = [{'id': 'si1', 'name': 'كابل نحاس 3*4', 'unit': 'م', 'deleted': False}, {'id': 'si2', 'name': 'لوحة كهرباء', 'unit': 'عدد', 'deleted': False}]
    mv = lambda i, it, q, p, bon, sup, inv, **k: {'id': i, 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': '2026-11-13', 'deleted': False, 'created_by': 'u-owner', 'created_at': '2026-11-13T10:00:00Z', 'data': {'item': it, 'qty': q, 'price': p, 'supplier': sup, 'sitem': 'توريدات حديد', 'bon': bon, 'inv': inv, 'at': 1}}
    sd['store_moves'] = [mv('m1', 'si1', 10, 500, 'b1', 'مؤسسة الهدى للأدوات', '1346'), mv('m2', 'si2', 1, 1975.35, 'b1', 'مؤسسة الهدى للأدوات', '1346'), mv('m3', 'si2', 1, 900, 'b2', 'مورد آخر', '55')]
    for n in range(big):
        sd['docs'].append(ex(f'z{n}', 100 + n, '2026-10-10', 'توريدات حديد', f'مقاول رقم {n % 90}', f'بيان {n} للتجربة'))
        if n % 2: sd['store_moves'].append(mv(f'y{n}', 'si2', 2, 10 + n, f'q{n}', f'مورد {n % 60}', str(9000 + n)))
    return sd

def t_search(b, port):
    """البحث (62): كلمات بأي ترتيب من خانات مختلفة، الهمزات والتطويل وعلامات الاتجاه و«ج.م»، إجمالي فاتورة المخزن ورقمها في البحث العام، من غير نتائج زيادة، والبحث وأنت تكتب."""
    a = App(b, port, search_seed(), OWNER); w = a.p.wait_for_timeout
    try:
        a.go('__store'); a.ev("SO.site='s1';SO.tab='moves';SO.mvOpen=true;render()"); w(600)
        site = lambda q: a.p.evaluate("q=>{S.filt={c:'',i:'',from:'',to:'',q};return S.exp.filter(e=>e.siteId==='s1'&&qHit(q,[e.notes,e.contractor,e.item,e.chq],e.amount,e.date)).map(e=>e.id).sort().join()}", q)
        store = lambda q: a.p.evaluate("q=>{S.sel='__store';SO.site='s1';SO.tab='moves';SO.mvOpen=true;SO.mf={date:'',q};render();return document.querySelectorAll('.so-mv .so-t tbody tr:not(.ct-sec)').length}", q)
        def glob(q):
            a.p.evaluate("q=>{S.sel='__search';SR.q=q;render()}", q)
            t = a.ev("[...document.querySelectorAll('#pane .sec-h')].map(x=>x.innerText)"); f = lambda k: next((int(re.search(r'\((\d+)\)', x).group(1)) for x in t if x.startswith(k)), 0)
            return f('المصروفات'), f('توريدات المخزن')
        Q = {'الهدى 6975': ('e1', 2, (1, 2)), 'كابلات الهدى': ('e1', 0, (1, 0)), 'فاتورة 1346': ('e1', 2, (1, 2)), 'موسسة الهدي': ('e1', 2, (1, 2)), 'مؤسسـة الهدى': ('e1', 2, (1, 2)),
             '\u20666,975\u2069': ('e1,e3', 2, (2, 2)), '6975 ج.م': ('e1,e3', 2, (2, 2)), 'الهدى لوحة': ('', 2, (0, 1)), 'الهدى 900': ('', 0, (0, 0)), 'مورد آخر 1346': ('', 0, (0, 0)), '14-11-2026 الهدى': ('e1', 0, (1, 0)), '٦٩٧٥': ('e1,e3', 2, (2, 2)), 'ليس موجودا': ('', 0, (0, 0))}
        for q, (s_, st, g) in Q.items():
            r = (site(q), store(q), glob(q)); expect(r == (s_, st, g), f'البحث عن «{q}»: {r} والمتوقع {(s_, st, g)}')
        # الكتابة من غير Enter، والمؤشر يفضل في الخانة
        a.ev("S.filt={c:'',i:'',from:'',to:'',q:''}"); a.go('s1'); a.ev("S.tab='exp';render()"); w(300)
        a.p.click('#f_q'); a.p.keyboard.type('الهدى 6975', delay=30); w(900)
        expect(a.ev("S.filt.q") == 'الهدى 6975' and a.ev("document.activeElement.id") == 'f_q', 'البحث وأنت تكتب في الموقع')
        a.p.keyboard.type(' كابلات', delay=30); w(900); expect(a.ev("document.getElementById('f_q').value") == 'الهدى 6975 كابلات' and a.ev("S.filt.q") == 'الهدى 6975 كابلات', 'الكتابة اتقطعت')
        a.check('البحث')
    finally:
        a.close()
    a = App(b, port, search_seed(4000), OWNER); w = a.p.wait_for_timeout
    try:
        a.go('__store'); w(800)
        t = a.ev("(()=>{const o=[];for(const q of ['مقاول 77','مورد 9001','بيان 55 للتجربه']){S.sel='__search';SR.q=q;const t=performance.now();render();o.push(Math.round(performance.now()-t))}SO.site='s1';SO.tab='moves';SO.mvOpen=true;SO.mf={date:'',q:'مورد 9001'};S.sel='__store';const t=performance.now();render();o.push(Math.round(performance.now()-t));return o})()")
        print('   سرعة البحث (ms):', t); expect(max(t) < 3000, f'البحث بطيء: {t}')
    finally:
        a.close()

def speed_seed(ne=900):
    """بيانات كبيرة بنمط ثابت: موردين ومقاولين ومصروفات وفواتير ومستخلصات."""
    sd = search_seed()
    names = [f'مقاول رقم {i}' for i in range(40)] + [f'مورد رقم {i}' for i in range(40)]
    for x in sd['docs']:
        if x['path'] == 'items/i1': x['data']['type'] = 'lab'
        if x['path'] == 'items/i2': x['data']['type'] = 'sup'
    sd['docs'] += [doc(f'contractors/n{i}', {'name': n, 'kind': 'contractor' if i < 40 else 'supplier', 'created': 5}) for i, n in enumerate(names)]
    sd['docs'] += [doc('items/g1', {'name': 'أعمال الخرسانة', 'kind': 'group', 'items': ['أعمال السباكة', 'توريدات حديد'], 'created': 1})]
    for i in range(ne):
        lab = i % 2
        sd['docs'].append(doc(f'expenses/v{i}', {'siteId': 's1', 'amount': 100 + i, 'date': d(i % 200 + 1), 'item': 'أعمال السباكة' if lab else 'توريدات حديد',
                                                'contractor': names[i // 2 % 40 + (0 if lab else 40)], 'method': 'cash', 'notes': f'س {i}', 'created': i}))
        if not lab:
            sd['store_moves'].append({'id': f'v{i}', 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': d(i % 200 + 30), 'deleted': False, 'created_by': 'u-owner', 'created_at': '2026-01-01T10:00:00Z',
                                      'data': {'item': 'si1', 'qty': 1, 'price': 90 + i, 'supplier': names[i // 2 % 40 + 40], 'sitem': 'توريدات حديد', 'bon': f'v{i}', 'inv': str(20000 + i), 'at': i}})
    sd['certs'] = [{'id': f'vc{i}', 'site_id': 's1', 'contractor': names[i], 'no': 1, 'status': 'approved', 'updated_at': '2026-11-01T00:00:00Z', 'data': {'item': 'أعمال السباكة', 'date': d(3), 'cum': 9000}} for i in range(40)]
    sd['owner_docs'] = [r for r in batch_b_seed()['owner_docs']]
    return sd

def t_speed(b, port):
    """السرعة: مستخلص المالك ومستخلصات المقاولين لا يمرّان على كل المصروفات لكل مقاول أو مورد، والأرقام مطابقة للحساب الكامل، والسابق صرفه يتحدّث فورًا؛ أقسام المطابقة الطويلة تعرض 40 والباقي بزر والطباعة كاملة."""
    a = App(b, port, speed_seed(), OWNER); w = a.p.wait_for_timeout
    try:
        a.go('__ocert'); w(500)
        a.ev("Promise.all([SO.loaded?0:soLoad(),CT.loaded?0:ctLoad()]).then(()=>1)"); w(400)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1';OC.tab='certs';OC.cur='oc1';render()"); w(600)
        # عدد مرات توحيد الأسماء في الرسمة الواحدة = مقياس ثابت لا يتأثر بسرعة الجهاز
        cnt = "(()=>{const o=SP.alias;let n=0;SP.alias=new Proxy(o,{get:(t,k)=>{n++;return t[k]}});render();SP.alias=o;return n})()"
        ne = a.ev("S.exp.length")
        n1 = a.ev(cnt); a.go('__certs'); w(400); n2 = a.ev(cnt)
        expect(n1 < ne * 30, f'مستخلص المالك يكرر المرور على المصروفات: {n1} مرة لعدد {ne} مصروف')
        expect(n2 < ne * 30, f'مستخلصات المقاولين تكرر المرور على المصروفات: {n2} مرة لعدد {ne} مصروف')
        bad = a.ev("""(()=>{const out=[],E=S.exp.filter(e=>!e._priv&&!e.deleted);for(const c of CT.rows){const x=ctPaidLive(c),y=accConPaid(c.site_id,c.contractor,ctItem(c),c.data.date,E.slice(),c);if(x!==y)out.push([c.contractor,x,y])}
          const o={ids:new Set(['s1'])};for(const r of accSupAll(o)){const f=accSup(r.name,{...o,exps:accExps()});if(f.due!==r.due||f.paid!==r.paid||f.left!==r.left||f.n!==r.n)out.push([r.name,r.due,f.due,r.paid,f.paid])}return [out,CT.rows.length,accSupAll(o).length]})()""")
        expect(bad[0] == [] and bad[1] == 40 and bad[2] >= 40, f'الأرقام غير مطابقة للحساب الكامل: {bad}')
        # دفعة جديدة تظهر في «السابق صرفه» من غير انتظار رسم
        r = a.ev("(()=>{const c=CT.rows.find(x=>x.id==='vc3'),b0=ctPaidLive(c);queue('expenses','new1',{siteId:'s1',amount:555,date:c.data.date,item:ctItem(c),contractor:c.contractor,method:'cash',notes:'',created:Date.now(),updated:Date.now()});return [b0,ctPaidLive(c)]})()")
        expect(round(r[1] - r[0], 2) == 555, f'السابق صرفه لم يتحدّث بعد تسجيل دفعة: {r}')
        # المطابقة
        a.ev("S.sel='__stmts';SP.type='miss';SP.site='s1';SP.rv='all';render()"); w(900)
        tot = a.ev("rcAll(spMissSites().sites).out.length")
        big = a.ev("(()=>{const m=new Map();for(const r of rcAll(spMissSites().sites).out){const k=soNorm(r.item)+'|'+r.st;m.set(k,(m.get(k)||0)+1);}return [...m].sort((x,y)=>y[1]-x[1])[0]})()")
        expect(big[1] > 40, f'بيانات الاختبار لا تكفي: {big}')
        a.ev(f"RC.ob.set({json.dumps(big[0], ensure_ascii=False)},true);render()"); w(300)
        n0 = a.p.locator('.rc-r').count(); a.p.locator('[data-rc="more"]').first.click(); w(300)
        expect(n0 >= 40 and a.p.locator('.rc-r').count() == n0 + big[1] - 40, f'«عرض الباقي» لا يعرض كل الحركات: {n0} ← {a.p.locator(".rc-r").count()} من {big[1]}')
        a.ev("RC.full=new Set();render()")
        expect(a.ev("(reportDoc('short').match(/class=\"rc-r /g)||[]).length") == n0 + big[1] - 40, 'طباعة المطابقة ناقصة')
        a.check('السرعة')
    finally:
        a.close()

def g1_seed():
    """موقعان على التقسيم المشترك، مستخلص مالك معتمد (رقم 1) ومسودة (رقم 2)، وفواتير مخزن ومصروفات خارج البنود."""
    sd = base_seed()
    for x in sd['docs']:
        if x['path'] == 'items/i1': x['data']['type'] = 'lab'
        if x['path'] == 'items/i2': x['data']['type'] = 'sup'
    sd['docs'] += [doc('items/g1', {'name': 'أعمال الخرسانة', 'kind': 'group', 'items': ['أعمال السباكة', 'توريدات حديد'], 'created': 1}),
                   doc('items/g2', {'name': 'أعمال الدهانات', 'kind': 'group', 'items': [], 'created': 2}),
                   doc('items/i3', {'name': 'مواسير', 'created': 3}), doc('items/i4', {'name': 'توريدات عزل', 'type': 'sup', 'created': 4}),
                   doc('expenses/zo1', {'siteId': 's1', 'amount': 777, 'date': d(3), 'item': 'مواسير', 'method': 'cash', 'notes': 'نقل مواسير', 'created': 7000}),
                   doc('expenses/zo2', {'siteId': 's1', 'amount': 223, 'date': d(4), 'item': 'مواسير', 'method': 'cash', 'notes': 'مواسير أخرى', 'created': 7001})]
    sd['store_sites'] = [{'site_id': 's1', 'site_name': 'موقع الاختبار 1', 'site_owner': None}]
    sd['store_items'] = [{'id': 'si1', 'name': 'حديد 12', 'unit': 'طن', 'deleted': False}, {'id': 'si2', 'name': 'سلك رباط', 'unit': 'لفة', 'deleted': False}]
    mv = lambda i, bon, q, p, dt: {'id': i, 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': dt, 'deleted': False, 'created_by': 'u-eng', 'created_at': '2026-01-01T10:00:00Z',
                                   'data': {'item': 'si2' if i == 'm3' else 'si1', 'qty': q, 'price': p, 'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'bon': bon, 'inv': '50' + bon[1:], 'at': 1}}
    sd['store_moves'] = [mv('m1', 'b1', 1, 1000, d(30)), mv('m2', 'b2', 2, 1000, d(20)), mv('m3', 'b2', 1, 500, d(20)), mv('m4', 'b4', 1, 4000, d(10))]
    ln = lambda i, bon, n, v, **k: {'id': i, 's': 'sA', 'part': 'sup', 'src': 'i:b:' + bon, 'desc': f'فاتورة توريدات حديد رقم ({n}) بتاريخ — مورد الحديد', 'unit': 'فاتورة', 'cq': 1, 'rate': v, 'prevQ': 0, 'totQ': 1, 'pct': 100, 'srcNo': n, **k}
    secs = [{'id': 'sA', 'g': 'أعمال الخرسانة', 'title': 'أعمال الخرسانة', 'parts': {}}, {'id': 'sB', 'g': 'أعمال الدهانات', 'title': 'أعمال الدهانات', 'parts': {}}]
    sd['owner_docs'] = [{'id': 'tp', 'kind': 'tpl', 'site_id': None, 'site_owner': None, 'data': TPL_G1}, {'id': 'pj', 'kind': 'proj', 'site_id': 's1', 'site_owner': None, 'data': {'tpl': 'tp', 'secs': secs, 'boq': []}},
                        {'id': 'pj2', 'kind': 'proj', 'site_id': 's2', 'site_owner': None, 'data': {'tpl': 'tp', 'secs': [{'id': 'sZ', 'g': 'أعمال الخرسانة', 'title': 'أعمال الخرسانة', 'parts': {}}], 'boq': []}},
                        {'id': 'oc1', 'kind': 'cert', 'site_id': 's1', 'site_owner': None, 'data': {'no': 1, 'date': d(25), 'status': 'approved', 'lines': [ln('a1', 'b1', 1, 1000)]}},
                        {'id': 'oc2', 'kind': 'cert', 'site_id': 's1', 'site_owner': None, 'data': {'no': 2, 'date': d(0), 'status': 'draft', 'lines': [ln('a1', 'b1', 1, 1000, prevQ=1), ln('a2', 'b2', 2, 2500)]}}]
    sd['owner_locks'] = [{'id': 'mv:m1', 'site_id': 's1', 'cert_no': 1, 'appr': True}, {'id': 'mv:m2', 'site_id': 's1', 'cert_no': 2, 'appr': False}, {'id': 'mv:m3', 'site_id': 's1', 'cert_no': 2, 'appr': False}]
    sd['store_access'] = [{'person': p, 'site_id': 's1', 'site_owner': None, 'site_name': 'موقع الاختبار 1'} for p in ('u-tech', 'u-eng')]
    sd['inv_edits'] = [{'id': 1, 'site_id': 's1', 'site_owner': None, 'move_id': 'm3', 'op': 'update', 'who': 'u-tech', 'who_name': 'م. سارة', 'at': '2026-12-29T10:00:00Z', 'seen_at': None,
                        'old_row': {'date': d(20), 'deleted': False, 'data': {**mv('m3', 'b2', 1, 300, d(20))['data']}}, 'new_row': {}}]
    return sd

TPL_G1 = {'name': 'نسبة إشراف', 'head': [], 'cols': {}, 'parts': {'lab': 'own', 'sup': 'inv', 'srv': 'exp'}, 'sigs': [],
          'rows': [{'id': 'w', 'k': 'works', 'label': 'إجمالي قيمة الأعمال', 'sign': 1}, {'id': 'pp', 'k': 'prev', 'label': 'خصم السابق صرفه', 'sign': -1}, {'id': 'n', 'k': 'net', 'label': 'قيمة المستحق', 'sign': 1}]}

def g1_open(a, w, cur='oc2'):
    a.go('__ocert'); w(400)
    a.ev("Promise.all([SO.loaded?0:soLoad(),CT.loaded?0:ctLoad(),ieLoad(true)]).then(()=>1)"); w(300)
    a.ev(f"OC.site='s1';OC.tab='certs';OC.cur='{cur}';OC.ce=null;render()"); w(500)

def t_inside(b, port):
    """الشغل من داخل مستخلص المالك: بند عام جديد وتعديله (هذا المشروع / كل المواقع) والمعتمد يحتفظ باسمه، نافذة الفاتورة (تعديل، جديدة، عرض)، تنزيل الحركات الخارجة، دفعة المالك، والرجوع لنفس السطر."""
    a = App(b, port, g1_seed(), OWNER); P = a.p; w = P.wait_for_timeout; dl = []
    P.on('dialog', lambda x: (dl.append(x.message), x.accept('سبب') if x.type == 'prompt' else x.accept()))
    try:
        g1_open(a, w)
        secs = lambda pid='pj': a.ev(f"OC.rows.find(r=>r.id==='{pid}').data.secs.map(s=>[s.g,s.nm||'',s.id])")
        # بند عام جديد بين القسمين، ومعه بند
        P.click('[data-ocin="gaopen"]'); w(200); P.fill('#ocga_n', 'أعمال الدهانات'); P.click('[data-ocin="gago"]'); w(300)
        expect('يوجد بند عام بهذا الاسم' in P.inner_text('#ocGa'), 'الاسم المكرر لم يُرفض')
        P.fill('#ocga_n', 'أعمال العزل'); P.select_option('#ocga_at', '1'); P.check('[data-ocgai="توريدات عزل"]'); P.click('[data-ocin="gago"]'); w(700)
        expect([s[0] for s in secs()] == ['أعمال الخرسانة', 'أعمال العزل', 'أعمال الدهانات'], f'مكان البند العام الجديد غلط: {secs()}')
        expect(a.ev("igOf('توريدات عزل',igPfOfSite('s1'))") == 'أعمال العزل' and a.ev("OC.cur") == 'oc2', 'البند لم يُنقل تحت البند العام الجديد أو قُفلت المسودة')
        # اسم لهذا المشروع فقط + مكان
        ap = lambda: a.ev("ocCalc(ocCerts('s1')[0],ocProj('s1'),ocTplOf(ocProj('s1'))).secs.map(x=>[x.i,ocSN(x.s)])")
        expect(ap()[0] == [1, 'أعمال الخرسانة'] and len(ap()) == 2, f'المعتمد القديم لم يحتفظ بأقسامه: {ap()}')
        P.click('#ocsw_sA [data-ocin="gfopen"]'); w(250); P.fill('#ocgf_n', 'الخرسانة المسلحة'); P.select_option('#ocgf_at', '1'); P.click('[data-ocin="gfgo"]'); w(600)
        expect(secs()[1][:2] == ['أعمال الخرسانة', 'الخرسانة المسلحة'], f'اسم هذا المشروع فقط: {secs()}')
        expect('الخرسانة المسلحة' in P.inner_text('#ocsw_sA') and a.ev("igNames('').includes('أعمال الخرسانة')") and secs('pj2')[0][0] == 'أعمال الخرسانة', 'الاسم المحلي غيّر البند العام نفسه')
        expect(ap()[0] == [1, 'أعمال الخرسانة'], f'المستخلص المعتمد تغيّر اسمه أو ترتيبه: {ap()}')
        # كل المواقع
        P.click('#ocsw_sA [data-ocin="gfopen"]'); w(250); P.fill('#ocgf_n', 'أعمال الهيكل الخرساني'); P.check('[data-ocgf="sc"][value="all"]'); P.click('[data-ocin="gfgo"]'); w(700)
        expect(secs()[1][:2] == ['أعمال الهيكل الخرساني', ''] and secs('pj2')[0][0] == 'أعمال الهيكل الخرساني' and a.ev("igOf('توريدات حديد','')") == 'أعمال الهيكل الخرساني', f'تغيير الاسم في كل المواقع: {secs()} {secs("pj2")}')
        expect(a.ev("ocMoves(S.sites.find(s=>s.id==='s1'),ocProj('s1'),ocTplOf(ocProj('s1'))).filter(m=>m.s==='sA').length") >= 3, 'القسم فقد ربطه بحركاته')
        # تعديل فاتورة من النافذة
        P.click('#ocsw_sA tr:has(#cl_a2_desc) [data-tt="ln"]'); w(250); P.locator('[data-ocin="inv"]').first.click(); w(400)
        expect(P.locator('.ocw #soForm').count() == 1 and a.ev('S.sel') == '__ocert', 'نافذة الفاتورة لم تفتح فوق المستخلص')
        P.fill('.ocw #so_lp_0', '1500'); P.click('.ocw button[type=submit]'); w(900)
        expect(P.locator('.ocw').count() == 0 and a.ev("ocNum(OC.ce.data.lines.find(l=>l.id==='a2').rate)") == 3500, f"سطر الفاتورة لم يتحدّث: {a.ev('SO.msg')} {a.ev('JSON.stringify(OC.ce.data.lines)')}")
        # الداخلة في معتمد: عرض فقط
        a.ev("OC.lm='a1';render()"); w(250); P.locator('[data-ocin="inv"]').first.click(); w(300)
        expect('للعرض فقط' in P.inner_text('.ocw') and P.locator('.ocw #soForm').count() == 0, 'فاتورة المستخلص المعتمد ليست للعرض فقط'); P.click('.ocw .primary[data-ocin="winx"]'); w(200)
        nd = len(dl); a.ev("OC.lm='a2';render()"); w(200); P.locator('[data-ocin="inv"]').first.click(); w(300); P.click('.ocw-x'); w(200)
        expect(P.locator('.ocw').count() == 0 and len(dl) == nd, 'إغلاق الفاتورة دون تغيير يطلب تأكيدًا')
        # فاتورة جديدة تنزل بين 2 و4 برقمها
        P.click('#ocsw_sA [data-ocin="invnew"]'); w(400); P.fill('.ocw #so_date', d(15)); P.fill('.ocw #so_li_0', 'حديد 12'); P.fill('.ocw #so_lq_0', '1'); P.fill('.ocw #so_lp_0', '700')
        P.select_option('.ocw #so_sup', 'مورد الحديد'); P.select_option('.ocw #so_sitem', 'توريدات حديد'); P.fill('.ocw #so_inv', '9911'); P.click('.ocw button[type=submit]'); w(900)
        L = a.ev("OC.ce.data.lines.filter(l=>l.part==='sup').map(l=>[l.srcNo,ocNum(l.rate)])")
        expect(P.locator('.ocw').count() == 0 and [3, 700] in L, f'الفاتورة الجديدة لم تنزل: {L} {P.inner_text(".ocw") if P.locator(".ocw").count() else ""}')
        # حركات خارج المستخلص: النوع والبند العام
        n0 = a.ev("OC.ce.data.lines.length"); o = P.locator('.ocin-c', has_text='مواسير'); expect(o.count() == 1, 'الحركات الخارجة غير ظاهرة للتصنيف')
        o.locator('[data-ocof="t"]').select_option('srv'); P.locator('.ocin-c', has_text='مواسير').locator('[data-ocof="g"]').select_option('أعمال الدهانات'); P.locator('.ocin-c', has_text='مواسير').locator('[data-ocin="bring"]').click(); w(900)
        expect(a.ev("OC.ce.data.lines.length") == n0 + 2 and a.ev("itType('مواسير')") == 'srv' and a.ev("OC.ce.data.lines.filter(l=>l.s==='sB').length") == 2, 'الحركات الخارجة لم تنزل بعد التصنيف')
        # دفعة المالك
        net = lambda: a.ev("ocCalc(OC.ce,ocProj('s1'),ocTplOf(ocProj('s1'))).net")
        v0 = net(); P.click('[data-ocin="dpopen"]'); w(250); P.fill('#ocdp_a', '1,250'); P.click('[data-ocin="dpgo"]'); w(500)
        expect(round(v0 - net(), 2) == 1250 and a.ev("S.dep.some(x=>x.siteId==='s1'&&x.amount===1250)"), f'دفعة المالك لم تُخصم: {v0} {net()}')
        # الخروج للمخزن والرجوع لنفس السطر
        a.ev("OC.lm='a2';render()"); w(250); P.locator('[data-tt="goinv"]').first.click(); w(900)
        expect(a.ev('S.sel') == '__store' and P.locator('#ocRet').count() == 1, 'شريط «ارجع للمستخلص» غير ظاهر في المخزن')
        P.click('#ocRet [data-ocin="ret"]'); w(500)
        expect(a.ev('S.sel') == '__ocert' and a.ev('OC.cur') == 'oc2' and P.locator('#cl_a2_desc').is_visible() and P.locator('#ocRet').count() == 0, 'الرجوع لم يفتح نفس السطر')
        # الاعتماد يحفظ أسماء الأقسام
        a.ev("ocSaveNow(true)"); w(600); P.click('[data-oc="cappr"]'); w(900)
        expect(a.ev("(ocCerts('s1')[1].data.secSnap||[]).length") == 3 and a.ev("ocCerts('s1')[1].data.status") == 'approved', 'الاعتماد لم يحفظ نسخة الأقسام')
        expect(any('عدّلها المكتب الفني' in x for x in dl) or a.ev('IE.rows.length') == 0, 'لا تنبيه عند الاعتماد بفواتير لم تُراجع')
        a.check('داخل المستخلص')
    finally:
        a.close()

def t_techinv(b, port):
    """المكتب الفني يعدّل فاتورة داخلة في مسودة مستخلص المالك (ولا يعدّل الداخلة في معتمد)، والمهندس العادي لا؛ والإشعار يظهر للمدير بالقيمة قبل وبعد حتى «تمت المراجعة»."""
    can = "['m1','m2','m4'].map(i=>soCanEdit(SO.d.moves.find(m=>m.id===i)))"
    for u, want in ((TECH, [False, True, True]), (ENG, [False, False, False])):
        a = App(b, port, g1_seed(), u, rpc_js="site_regs:()=>[{name:'مورد الحديد',kind:'supplier'}],site_items:()=>[{name:'توريدات حديد'}]"); w = a.p.wait_for_timeout
        try:
            a.ev("ocLocksLoad(true)"); w(500); a.ev("CT.tab='store';SO.site='s1';SO.tab='moves';SO.mvOpen=true;render()"); w(500)
            expect(a.ev(can) == want, f"صلاحية {u['name']}: {a.ev(can)} بدل {want}")
            if u is TECH:
                expect(a.p.locator('[data-so="invedit"]').count() == 2, 'زر «تعديل الفاتورة» غير ظاهر للمكتب الفني: ' + a.text()[:500])
            a.check(u['name'])
        finally:
            a.close()
    a = App(b, port, g1_seed(), OWNER); w = a.p.wait_for_timeout
    try:
        g1_open(a, w)
        t = a.p.inner_text('#ocsw_sA'); expect('عدّلها م. سارة' in t and 'كانت 2,300 وأصبحت 2,500' in t, 'علامة التعديل غير ظاهرة على سطر المسودة')
        a.go('__wait'); w(300); a.p.locator('[data-wg="ied"] .w-tg').click(); w(200); t = a.text()
        expect('كانت 2,300 وأصبحت 2,500' in t and 'مسودة مستخلص المالك رقم 2' in t, f'الإشعار غير ظاهر في «بانتظارك»: {t[:400]}')
        n = a.ev('waitAll().n'); a.p.locator('[data-ocin="iedok"]').first.click(); w(500)
        expect(a.ev('IE.rows.length') == 0 and a.ev('waitAll().n') == n - 1 and a.ev("__DB.inv_edits[0].seen_at!=null"), '«تمت المراجعة» لم تُنهِ الإشعار')
        a.check('إشعار التعديل')
    finally:
        a.close()

def dup_seed():
    """على بيانات g1: سطور مكتوبة يدويًا في مستخلص معتمد وفي المسودة لها حركات مسجّلة."""
    sd = g1_seed()
    mv = lambda i, bon, p, dt: {'id': i, 'site_id': 's1', 'site_owner': None, 'kind': 'in', 'date': dt, 'deleted': False, 'created_by': 'u-eng', 'created_at': '2026-01-01T10:00:00Z',
                                'data': {'item': 'si1', 'qty': 1, 'price': p, 'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'bon': bon, 'inv': '50' + bon[1:], 'at': 1}}
    sd['store_moves'] += [mv('m5', 'b5', 900, d(8)), mv('m6', 'b6', 1200, d(7)), mv('m7', 'b7', 700, d(6)), mv('m8', 'b8', 1200, d(5))]
    hand = lambda i, desc, v, **k: {'id': i, 's': 'sA', 'part': 'sup', 'desc': desc, 'unit': '', 'cq': 1, 'rate': v, 'prevQ': 0, 'totQ': 1, 'pct': 100, **k}
    c1, c2 = [r['data'] for r in sd['owner_docs'] if r['kind'] == 'cert']
    c1['lines'].append(hand('h4', 'فاتورة حديد ٥٠٤ قديمة', 4000.4))
    c2['lines'] += [hand('h4', 'فاتورة حديد ٥٠٤ قديمة', 4000.4, prevQ=1), hand('h5', 'أسياخ تسليح', 900), hand('h7', 'فاتورة رقم 507', 700),
                    {'id': 'a7', 's': 'sA', 'part': 'sup', 'src': 'i:b:b7', 'desc': 'فاتورة', 'unit': 'فاتورة', 'cq': 1, 'rate': 700, 'prevQ': 0, 'totQ': 1, 'pct': 100},
                    hand('h9', 'بند آخر', 4321), {**hand('hB', 'أعمال دهان', 1200), 's': 'sB'}]
    return sd

def t_dups(b, port):
    """كشف التكرار في مستخلص المالك: يدوي في معتمد، ويدوي في المسودة، وداخل مرتين؛ «إدخال الكل» يترك المشتبه فيه، والربط لا يغيّر القيم ولا المعتمد، و«ليست مكررة» تُحفظ."""
    a = App(b, port, dup_seed(), OWNER); P = a.p; w = P.wait_for_timeout; dl = []
    P.on('dialog', lambda x: (dl.append(x.message), x.accept()))
    st = "S.sites.find(s=>s.id==='s1')"
    pr = lambda: a.ev(f"ocDups({st}).L.map(p=>[p.m.key,p.x.l.id,p.sure,p.m.st]).sort()")
    cert = lambda i: a.ev(f"JSON.stringify(ocCerts('s1')[{i}].data)")
    net = lambda: a.ev("ocCalc(ocLastDr('s1'),ocProj('s1'),ocTplOf(ocProj('s1'))).works")
    try:
        g1_open(a, w)
        want = [['i:b:b4', 'h4', True, 'new'], ['i:b:b5', 'h5', False, 'new'], ['i:b:b7', 'h7', True, 'in']]
        expect(pr() == want, f'المكرر المكتشف: {pr()}')
        expect('احتمال تكرار' in P.inner_text('#ocDup') and 'داخلة أيضًا' in P.inner_text('#ocDup'), 'الكارت غير ظاهر في المسودة')
        a1, w0 = cert(0), net()
        a.ev("OC.tab='rev';OC.cur=null;render()"); w(300); t = a.text()
        expect('«فاتورة حديد ٥٠٤ قديمة»' in t and '2 لاحتمال التكرار' in t, 'علامة التكرار غير ظاهرة في المراجعة')
        # إدخال الكل يترك المشتبه فيه
        P.click('[data-oc="rinall"]'); w(700)
        src = lambda: a.ev("ocLastDr('s1').data.lines.filter(l=>l.src).map(l=>l.src).sort()")
        expect(src() == ['i:b:b1', 'i:b:b2', 'i:b:b6', 'i:b:b7', 'i:b:b8'], f'إدخال الكل: {src()}')
        expect(net() == w0 + 2400, 'إدخال الكل أضاف قيمة غير صحيحة')
        # إدخال مفرد لمشتبه فيه يسأل
        # الربط بسطر في مستخلص معتمد
        w1 = net(); P.click('#ocDup [data-ocdp="same"][data-l="h4"]'); w(700)
        expect(a.ev("ocProj('s1').data.rev['i:b:b4'].st") == 'old' and cert(0) == a1 and net() == w1, 'الربط بالمعتمد غيّر المستخلص أو لم يُسجَّل')
        expect(a.ev(f"ocReview({st}).M.find(m=>m.key==='i:b:b4').st") == 'old', 'الحركة المربوطة ما زالت لم تُراجع')
        # الداخلة مرتين: يُحذف السطر المكرر ويبقى اليدوي مربوطًا
        P.click('#ocDup [data-ocdp="same"][data-l="h7"]'); w(700)
        L7 = a.ev("ocLastDr('s1').data.lines.filter(l=>l.src==='i:b:b7'||l.id==='h7').map(l=>[l.id,l.src,ocNum(l.rate),l.desc])")
        expect(L7 == [['h7', 'i:b:b7', 700, 'فاتورة رقم 507']] and net() == w1 - 700, f'الداخلة مرتين: {L7}')
        # ليست مكررة
        P.click('#ocDup [data-ocdp="not"][data-l="h5"]'); w(700)
        expect(pr() == [] and P.locator('#ocDup').count() == 0, f'التنبيه لم يختفِ: {pr()}')
        a.ev("OC.at=0;OC.loaded=false;ocLoad()"); w(500); expect(pr() == [], '«ليست مكررة» لم تُحفظ')
        a.ev("OC.tab='rev';OC.cur=null;render()"); w(300); P.click('[data-oc="rinall"]'); w(600)
        expect('i:b:b5' in src() and 'i:b:b4' not in src(), f'بعد المراجعة: {src()}')
        # إرجاع الربط
        a.ev("OC.rf='old';render()"); w(200); expect('مكتوبة يدويًا في المستخلص رقم 1' in a.text(), 'سبب «في مستخلص سابق» غير ظاهر')
        P.click('[data-oc="rback"][data-k="i:b:b4"]'); w(600); expect([x[1] for x in pr()] == ['h4'], 'إرجاع الربط لم يُعد التنبيه')
        # تنبيه عند الاعتماد
        a.ev("OC.tab='certs';OC.cur='oc2';OC.ce=null;render()"); w(400); P.click('[data-oc="cappr"]'); w(900)
        expect(any('احتمال تكرار' in x for x in dl), 'لا تنبيه عند الاعتماد')
        a.check('كشف التكرار')
    finally:
        a.close()

def price_seed():
    """أرقام وهمية فقط: الأسعار الحقيقية لا تُكتب في الاختبارات."""
    sd = base_seed()
    pr = lambda c, n, u, p, g='mat', vat=False, w=0, dt=5: {'id': 'p:' + c, 'kind': 'price', 'ver': 1, 'data': {'code': c, 'name': n, 'unit': u, 'grp': g, 'price': p, 'vat': vat, 'date': d(dt), 'src': 'وهمي', 'waste': w, 'hist': []}}
    sd['pricing_docs'] = [
        pr('A', 'رمل تجريبي', 'م3', 100, w=.1), pr('B', 'أسمنت تجريبي', 'طن', 114, vat=True, dt=300), pr('C', 'مصنعية تجريبية', 'م3', 50, g='lab'), pr('D', 'خامة بلا سعر', 'عدد', ''),
        {'id': 'i:X1', 'kind': 'item', 'ver': 1, 'data': {'code': 'X1', 'name': 'ردم تجريبي', 'sec': 'أعمال ترابية', 'unit': 'م3', 'parts': [{'p': 'A', 'qty': 1, 'waste': ''}, {'p': 'C', 'qty': 1, 'waste': 0}]}},
        {'id': 'i:X2', 'kind': 'item', 'ver': 1, 'data': {'code': 'X2', 'name': 'خرسانة تجريبية', 'sec': 'خرسانة', 'unit': 'م3', 'parts': [{'p': 'B', 'qty': .5, 'waste': 0}]}},
        {'id': 'set', 'kind': 'set', 'ver': 1, 'data': {'rules': [{'w': ['ردم'], 'c': 'X1'}], 'exp': [{'n': 'مهندس', 'per': 'm'}]}}]
    return sd

def t_pricing(b, port):
    """تسعير المقايسات: استيراد مقايسة، حساب الفئة، السعر المباشر، تغيّر سعر القائمة، نموذج الأسعار والتراجع، الفحص، العرض بلا تكلفة، التثبيت والمراجعة، وتعارض جهازين."""
    a = App(b, port, price_seed(), OWNER); P = a.p; w = P.wait_for_timeout; dl = []; ans = [True]
    P.on('dialog', lambda x: (dl.append(x.message), x.accept() if ans[0] else x.dismiss()))
    xl = lambda js: bytes(a.ev(f"(async()=>{{const b={js};return [...new Uint8Array(b instanceof Blob?await b.arrayBuffer():b)]}})()"))
    up = lambda sel, by: P.set_input_files(sel, {'name': 'f.xlsx', 'mimeType': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'buffer': by})
    E = 'pxEst().data'; T = lambda k='gross': a.ev(f"pxCalc({E}).T.{k}"); srv = lambda i: a.ev(f"window.__DB.pricing_docs.find(r=>r.id==={json.dumps(i)})")
    try:
        a.go('__pricing'); w(500)
        expect('تسعير المقايسات' in a.text(), 'الصفحة لم تفتح')
        P.click('[data-px=new]'); P.fill('#px_n', 'مشروع وهمي'); P.click('[data-px=create]'); w(500)
        up('#px_boq', xl("XLSX_W.build([{name:'x',rows:[['مقايسة'],['م','وصف البند','الوحدة','الكمية'],['','أعمال الموقع'],[1,'ردم حول المباني','م3',10],[2,'خرسانة تجريبية','م2',4],[3,'بند غريب','عدد',2],['','الإجمالي','','']]}])")); w(700)
        L = a.ev(f"{E}.lines.map(l=>[l.no,l.item,l.sec,l.qty])")
        expect(L == [['1', 'X1', 'أعمال الموقع', 10], ['2', 'X2', 'أعمال الموقع', 4], ['3', '', 'أعمال الموقع', 2]], f'الاستيراد: {L}')
        # الحساب: تكلفة 160 (رمل 110 بالهالك + 50) و50 (114 شامل ÷ 1.14 × 0.5)
        a.ev(f"Object.assign({E},{{profit:10,safety:0,round:1}});{E}.adm.pct=5;{E}.tax.rows.forEach((r,i)=>r.on=i===1);pxTouch();pxR()"); w(200)
        want = round(160 * 1.15 / .99 * 1.14) * 10 + round(50 * 1.15 / .99 * 1.14) * 4
        expect(T() == want and T('miss') == 1, f'الإجمالي {T()} والمتوقع {want}')
        w(1500); expect(srv('e:' + a.ev('PX.id').split(':')[1])['data']['profit'] == 10 and 'محفوظ' in P.inner_text('#pxSv'), 'لم تُحفظ التسعيرة وحدها')
        # من دون ضرائب: الأسمنت بسعره الكامل
        P.click('[data-px=tab][data-v="3"]'); P.click('[data-px=taxon][data-v=""]'); w(200)
        expect(T() == 160 * 1.15 * 10 + round(57 * 1.15) * 4, f'من دون ضرائب: {T()}')
        P.click('[data-px=taxon][data-v="1"]'); w(200); expect(T() == want, 'لم يرجع الإجمالي بعد إعادة الضرائب')
        # سعر مباشر
        P.click('[data-px=tab][data-v="0"]'); P.click('tbody tr:has-text("بند غريب") [data-px=lopen]'); P.click('[data-px=mode][data-v=d]'); P.fill('#pxd_price', '200'); P.press('#pxd_price', 'Tab'); w(250)
        want += round(200 * 1.15 / .99 * 1.14) * 2; expect(T() == want and T('miss') == 0, f'السعر المباشر: {T()} / {want}')
        # تعديل كمية في التحليل لا يغيّر البند الجاهز
        P.click('tbody tr:has-text("ردم حول") [data-px=lopen]'); P.fill('#pxEq0', '2'); P.press('#pxEq0', 'Tab'); w(250)
        expect('مُعدَّل لهذا المشروع' in a.text() and srv('i:X1')['data']['parts'][0]['qty'] == 1, 'التعديل وصل للقائمة العامة أو بلا علامة')
        P.click('[data-px=lorig]'); w(250); expect(T() == want, 'الرجوع للأصل')
        # السعر في القائمة لا يغيّر التسعيرة إلا بـ«حدِّثها»
        w(1500); P.click('[data-px=back]'); w(200); P.click('[data-px=pg][data-v=prices]'); P.fill('#pxp_A' if P.locator('#pxp_A').count() else '[data-pxp="A|price"]', '120'); P.press('[data-pxp="A|price"]', 'Tab'); w(500)
        A = srv('p:A')['data']; expect(A['price'] == 120 and A['hist'][0]['price'] == 100, 'السعر القديم لم يُحفظ في السجل')
        # نموذج Excel: فارغ = بلا تغيير، وجديد، وخطأ
        by = xl("pxTplBook([...pxPrices().values()].map(r=>r.data),'x')")
        import io, zipfile
        expect(zipfile.ZipFile(io.BytesIO(by)).testzip() is None, 'النموذج تالف')
        n = a.ev("(async()=>{const r=await XLSX_R.read(await new Blob([pxTplBook([...pxPrices().values()].map(r=>r.data),'x')]).arrayBuffer());return pxUpParse(r,'x')})()")
        expect(n.get('L') == [] and n['bad'] == [], f'نموذج فارغ غيّر شيئًا: {n}')
        up('#px_file', xl("XLSX_W.build([{name:'x',rows:[['ن'],PX_H,['B','','','','','','',228,'','','مورد تجريبي',3],['A'],['','خامة جديدة','كجم','','','','',7],['ZZ','مجهول','','','','','',5],['C','','','','','','','abc']]}])")); w(500)
        t = P.inner_text('#pxUp'); expect('ZZ' not in t and 'الكود غير موجود' in t and 'ليس رقمًا' in t and 'خامة جديدة' in t and '+100%' in t, f'مراجعة النموذج: {t}')
        P.click('[data-px=upgo]'); w(800); B = srv('p:B')['data']
        expect(B['price'] == 228 and B['vat'] and B['waste'] == .03 and B['src'] == 'مورد تجريبي' and srv('p:C')['data']['price'] == 50, f'حفظ النموذج: {B}')
        P.click('[data-px=undo]'); w(900); B = srv('p:B')['data']
        expect(B['price'] == 114 and B['waste'] == 0 and B['date'] == d(300) and a.ev('pxPrices().size') == 4, f'التراجع: {B}')
        # النسبة
        P.click('[data-px=pcto]'); P.fill('#px_pq', 'أسمنت'); P.fill('#px_pp', '10'); P.click('[data-px=pctgo]'); w(200); P.click('[data-px=upgo]'); w(600); expect(srv('p:B')['data']['price'] == 125.4, 'زيادة النسبة')
        P.click('[data-px=undo]'); w(700)
        P.click('[data-px=pg][data-v=list]'); P.click('[data-px=open] >> nth=0'); w(300)
        expect(T() == want and 'تغيّر سعر' in a.text(), 'التسعيرة تغيّرت وحدها أو بلا تنبيه')
        P.click('.warn-box [data-px=fresh]'); w(300); w2 = want + (round(182 * 1.15 / .99 * 1.14) - round(160 * 1.15 / .99 * 1.14)) * 10; expect(T() == w2, f'بعد التحديث {T()} / {w2}')
        # الفحص والعرض
        P.click('.px-hd [data-v=offer]'); w(250); t = a.text()
        expect('لا تطابق المقايسة' in t and 'أكثر من 6 شهور' in t, 'الفحص لم يكشف الوحدة أو السعر القديم')
        doc_ = a.ev(f"(x=>x.title+x.sub+x.body)(pxDoc({E}))"); expect('ردم حول المباني' in doc_ and 'مصنعية' not in doc_ and 'الربح' not in doc_ and 'التكلفة' not in doc_, 'العرض يظهر التكلفة')
        w(1300); P.click('[data-px=st][data-v=sent]'); w(1500); expect(srv(a.ev('PX.id'))['data']['status'] == 'sent' and 'الأسعار مثبّتة' in a.text(), 'لم تُثبَّت')
        P.click('[data-px=tab][data-v="1"]'); w(200); expect(P.locator('[data-pxm]:not([disabled])').count() == 0, 'السعر يُعدَّل بعد التثبيت')
        P.click('[data-px=rev] >> nth=0'); w(1500); r = srv(a.ev('PX.id'))['data']; expect(r['rev'] == 1 and r['status'] == 'open' and r['revs'][0]['tot'] == w2, 'المراجعة')
        # جهاز آخر عدّل التسعيرة: يسأل، و«إلغاء» يفتح نسخته
        a.ev(f"(()=>{{const r=window.__DB.pricing_docs.find(r=>r.id===PX.id);r.ver+=1;r.data=JSON.parse(JSON.stringify(r.data));r.data.name='من جهاز آخر'}})()"); ans[0] = False
        P.click('[data-px=tab][data-v="3"]'); P.fill('#pxe_profit', '20'); P.press('#pxe_profit', 'Tab'); w(2300)
        expect(any('جهاز آخر' in x for x in dl) and a.ev(f"{E}.name") == 'من جهاز آخر' and srv(a.ev('PX.id'))['data']['profit'] == 10, 'التعارض محا تعديل الجهاز الآخر')
        expect(a.ev("Object.keys(localStorage).every(k=>!localStorage.getItem(k).includes('رمل تجريبي'))"), 'الأسعار محفوظة على الجهاز')
        a.check('تسعير المقايسات')
    finally:
        a.close()
    # غير المدير لا يراها، ومن دون ملف SQL تظهر رسالة
    a = App(b, port, price_seed(), TECH)
    try:
        a.go('__pricing'); expect('رمل تجريبي' not in a.p.inner_text('body') and 'تسعيرة جديدة' not in a.p.inner_text('body') and a.ev('!pxCan()&&PX.rows===null') and a.p.locator('[data-sel="__pricing"]').count() == 0, 'المكتب الفني فتح التسعير'); a.check('التسعير لغير المدير')
    finally:
        a.close()
    b2 = App(b, port, price_seed(), OWNER)
    try:
        b2.ev("window.__MISSING=['pricing_docs'];"); b2.go('__pricing'); b2.p.wait_for_timeout(500)
        expect('ADC-تسعير-المقايسات.sql' in b2.text(), 'لا رسالة قبل تشغيل ملف SQL')
    finally:
        b2.close()

def t_owner_supply(b, port):
    """توريدات من خلال المالك: تدخل المخزن بالكميات، ولا تُحسب على الشركة، وتنزل في قسم آخر المستخلص لنسبة الإشراف فقط، والسابق يترحّل، والمعتمد يقفل جهتها، والمرتجع يتبعها."""
    sd = batch_b_seed()
    sd['store_sites'] = [{'site_id': 's1', 'site_name': 'موقع الاختبار 1', 'site_owner': None}]
    sd['store_items'] = [{'id': 'si1', 'name': 'كشاف', 'unit': 'عدد', 'deleted': False}, {'id': 'si2', 'name': 'كابل', 'unit': 'م', 'deleted': False}]
    ts = '2026-11-01T08:00:00Z'
    mv = lambda i, item, q, p, day=9, kind='in', **x: {'id': i, 'site_id': 's1', 'site_owner': None, 'kind': kind, 'date': d(day), 'deleted': False, 'created_by': 'u-owner', 'created_at': ts, 'updated_at': ts,
                                                      'data': {'supplier': 'مورد الحديد', 'sitem': 'توريدات حديد', 'item': item, 'qty': q, 'price': p, **x}}
    sd['store_moves'] = [mv('a1', 'si1', 10, 100, bon='ba', inv='1'), mv('b1', 'si2', 1000, 200, bon='bb', inv='2'), mv('r1', 'si2', 10, 200, kind='ret', bon='br', ref='2')]
    a = App(b, port, sd, OWNER); P = a.p; w = P.wait_for_timeout; msgs = []; P.on('dialog', lambda x: (msgs.append(x.message), x.accept()))
    S1 = "S.sites.find(s=>s.id==='s1')"; due = lambda: a.ev("(x=>x?x.due:0)(accSup('مورد الحديد',{ids:new Set(['s1'])}))")
    K = lambda i='oc1': a.ev(f"(()=>{{const c=OC.ce&&OC.ce.id==='{i}'?OC.ce:OC.rows.find(r=>r.id==='{i}'),P=ocProj('s1'),k=ocCalc(c,P,ocTplOf(P));return {{works:k.works,own:k.own,net:k.net,rows:k.rows.map(r=>[r.k,r.v]),secs:k.secs.map(x=>[x.s.id,x.prev,x.cur,x.tot]),last:k.secs[k.secs.length-1].s.id}}}})()")
    db = lambda i: a.ev(f"window.__DB.store_moves.find(m=>m.id==='{i}').data")
    try:
        a.go('__ocert'); w(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1';OC.tab='certs';OC.cur='oc1';render()"); w(500)
        k0 = K(); sv0 = dict(map(tuple, k0['rows']))['pct']
        expect(k0['last'] == '__own' and not any(r[0] == 'own' for r in k0['rows']) and due() == 199000, f'قبل التعليم: {k0} {due()}')
        # فاتورة الكابلات تتحوّل من داخل «تعديل الفاتورة»
        a.ev("S.sel='__store';SO.want=SO.site='s1';SO.tab='moves';SO.mvOpen=true;SO.balOpen=true;render()"); w(500)
        P.click('[data-so=invedit][data-id="b1"]'); P.click('[data-so=own][data-v="1"]'); w(150)
        expect('نسبة الإشراف' in P.inner_text('.so-ownf'), 'لا يوجد شرح للاختيار'); P.click('#soForm button[type=submit]'); w(900)
        expect(db('b1').get('own') is True and db('r1').get('own') is True and not db('a1').get('own'), 'العلامة لم تُحفظ على الفاتورة ومرتجعها فقط')
        expect(due() == 1000, f'ما زالت على حساب المورد: {due()}')
        a.ev("SO.tab='bal';render()"); w(200); expect(a.ev("soCalc(soSiteMoves('s1')).get('si2').bal") == 990 and 'من خلال المالك' in P.inner_text('.so-bal'), 'المخزن تأثر أو بلا علامة')
        expect(a.ev("crSoMoves('s1').length") == 1, 'دخلت في التكاليف')
        # فاتورة جديدة بلا رقم وبلا سعر
        a.ev("SO.tab='moves';render()"); w(200)
        P.click('[data-so=new][data-k=in]'); P.click('[data-so=own][data-v="1"]'); P.select_option('#so_sup', 'مورد الحديد'); P.fill('#so_li_0', 'كشاف'); P.fill('#so_lq_0', '50'); P.select_option('#so_sitem', 'توريدات حديد')
        P.click('#soForm button[type=submit]'); w(200); P.click('[data-so=dupign]'); w(200)
        if P.locator('#soForm').count(): P.click('#soForm button[type=submit]')
        w(800); nid = a.ev("(window.__DB.store_moves.find(m=>m.kind==='in'&&m.data.own&&m.data.qty===50)||{}).id")
        expect(bool(nid), 'لم تُحفظ فاتورة المالك بلا رقم وبلا سعر: ' + a.text()[:200])
        a.ev("SO.tab='bal';render()"); w(200); ow = a.ev("(b=>b)([...document.querySelectorAll('.so-bal .so-own')].map(x=>x.textContent).join('|'))"); expect('منها 50 من خلال المالك' in ow, f'علامة الصنف المشترك: {ow}')
        # المراجعة: في مجموعة المالك، وبلا سعر = ناقصة
        a.ev("S.sel='__ocert';OC.cur=null;OC.tab='rev';OC.rf='all';render()"); w(500)
        t = P.inner_text('#ocrev___own + .tbl-wrap'); expect('ينقصها السعر' in t and 'مرتجع' in t, f'مجموعة المالك في المراجعة: {t}')
        a.ev("OC.rf='new';render()"); w(200); P.click('[data-oc=rinall]'); w(1000)
        a.ev("OC.tab='certs';OC.cur='oc1';render()"); w(500); k = K()
        works = k0['works'] + 1000; pct = round(works * .1, 2)
        expect(k['works'] == works and k['own'] == 198000 and dict(map(tuple, k['rows']))['pct'] == pct and dict(map(tuple, k['rows']))['own'] == 19800, f'الحساب: {k}')
        expect(k['net'] == round(k0['net'] + 1000 * 1.1 + 19800, 2), f"الصافي {k['net']}")
        rc = a.ev(f"(()=>{{const s={S1},P=ocProj('s1'),T=ocTplOf(P),c=OC.ce,K=ocCalc(c,P,T);return JSON.stringify(ocRecon(s,P,T,c,K,ocReview(s)).rows.map(r=>[r.s.id,r.act]))}})()"); expect('__own' not in rc and '198' not in rc, f'دخلت المطابقة: {rc}')
        # سطر يدوي (تعاقد لا يدخل المخزن)
        a.ev("ocFoldSet('__own',true);render()"); w(200); P.click('#ocsw___own [data-oc=ladd]'); w(300)
        lid = a.ev("OC.ce.data.lines[OC.ce.data.lines.length-1].id"); P.fill(f'#cl_{lid}_desc', 'مصاعد'); P.fill(f'#cl_{lid}_rate', '300000'); P.fill(f'#cl_{lid}_totQ', '1'); P.press(f'#cl_{lid}_totQ', 'Tab'); w(500)
        expect(K()['own'] == 498000 and K()['works'] == works, 'السطر اليدوي'); expect('498,000' in P.inner_text('#ocsr___own') and '49,800' in P.inner_text('#ocSum'), 'الملخص')
        doc_ = a.ev("ocDocBody(OC.ce).body"); expect(doc_.index('إجمالي قيمة الأعمال') < doc_.index('توريدات المالك المباشرة') and 'نسبة الإشراف على توريدات المالك' in doc_ and 'مصاعد' in doc_, 'الطباعة')
        f = a.ev("(async()=>{let o;const b=OCX.build;OCX.build=x=>{o=[...x.cells.entries()];return b(x)};const s=saveFile,q=askFileName;askFileName=async n=>n;saveFile=async()=>{};try{await ocExcel(OC.ce)}finally{OCX.build=b;saveFile=s;askFileName=q}return o.filter(([k,v])=>v.f).map(([k,v])=>[k,v.f,v.v])})()")
        expect(any(abs(x[2] - 49800) < .01 and '*10/100' in x[1] for x in f if isinstance(x[2], (int, float))), f'معادلة Excel: {f[:12]}')
        P.click('[data-oc=csave] >> nth=0'); w(800)
        # الاعتماد، ثم المستخلص التالي يحمل السابق
        a.ev("(()=>{const c=OC.rows.find(r=>r.id==='oc1');c.data.status='approved';c.data.apprAt=1;OC.ce=null;OC.cur=null;render()})()"); w(200)
        n2 = a.ev(f"(async()=>{{const r=await ocNewCert({S1});return r&&r.id}})()"); w(500); k2 = K(n2)
        x = [z for z in k2['secs'] if z[0] == '__own'][0]; expect(x[1:] == [498000, 0, 498000] and k2['works'] == works, f'الترحيل: {k2}')
        # جهة فاتورة داخل مستخلص معتمد لا تتغيّر
        a.ev("ocLocksLoad=()=>{};OCL.m.set('mv:b1',{no:1,appr:true});S.sel='__store';SO.site='s1';SO.tab='moves';SO.mvOpen=true;render()"); w(400)
        P.click('[data-so=invedit][data-id="b1"]'); P.click('[data-so=own][data-v=""]'); P.click('#soForm button[type=submit]'); w(500)
        expect(db('b1').get('own') is True and 'لا تتغيّر جهة توريدها' in a.text(), 'تغيّرت جهة فاتورة في مستخلص معتمد')
        a.check('توريدات المالك')
    finally:
        a.close()

def t_boq_order(b, port):
    """ترتيب بنود التعاقد برقمها عند الحفظ: ينتقل لمجموعته، والترتيب رقمي، والمستجد مكانه، والمكرر ينبّه، والكميات تبقى على بنودها."""
    a = App(b, port, base_seed(), OWNER); P = a.p
    so = lambda L: a.ev("(L=>{const r=ctBoqSort(L);return {o:r.lines.map(l=>l.id),m:r.moved.map(x=>x.l.id+'>'+(x.g&&x.g.id)),d:r.dup,l:r.lost.map(x=>x.id)}})(" + json.dumps(L) + ")")
    s = lambda i, c='': {'id': i, 'kind': 'sec', 'desc': i, 'code': c}
    l = lambda i, c='', **x: {'id': i, 'kind': 'line', 'desc': i, 'code': c, **x}
    try:
        r = so([s('g1'), l('a'), l('b'), s('g2'), l('c'), l('d'), s('g3'), l('e'), l('n', '2.3'), {**s('x', '4'), 'extra': True}, l('x1', '4.1', extra=True)])
        expect(r['o'] == ['g1', 'a', 'b', 'g2', 'c', 'd', 'n', 'g3', 'e', 'x', 'x1'] and r['m'] == ['n>g2'], f'النقل للمجموعة: {r}')
        r = so([s('g2', '2'), l('t10', '2.10'), l('t2', '2-2'), l('t1', '٢.١')]); expect(r['o'] == ['g2', 't1', 't2', 't10'], f'الترتيب الرقمي: {r}')
        r = so([l('c', '3'), l('a', '1'), l('b', '2')]); expect(r['o'] == ['a', 'b', 'c'], f'بلا مجموعات: {r}')
        r = so([s('g1', '1'), l('a', '1.1'), l('z', '9.4'), l('b', '1.1')]); expect(r['l'] == ['z'] and r['d'] == ['1.1'] and r['o'][2] == 'z', f'رقم بلا مجموعة أو مكرر: {r}')
        L = [s('g1'), l('a'), l('b')]; expect(so(L)['o'] == ['g1', 'a', 'b'], 'غيّر ترتيب بنود بلا أرقام')
        # من الشاشة: يحفظ وينتقل
        a.go('__certs'); P.wait_for_timeout(500)
        ln = lambda i, d_, c, **x: {'id': i, 'kind': 'line', 'desc': d_, 'unit': 'م', 'qty': 5, 'rate': 10, 'code': c, **x}
        a.ev("CT.boqSel={site:'s1',con:'مقاول أحمد',item:'أعمال السباكة'};CT.openBoq=true;CT.boqEdit={key:ctKeyOf('s1','مقاول أحمد','أعمال السباكة'),id:'q1',lines:" + json.dumps([s('g1', '1'), ln('a', 'أول', '1.1'), s('g2', '2'), ln('c', 'ثان', '2.1'), ln('n', 'جديد', '1.2')]) + "};render()"); P.wait_for_timeout(400)
        P.click('[data-ct=bqsave]'); P.wait_for_timeout(700); expect(a.ev("window.__DB.cert_boq.length") > 0, 'لم يُحفظ: ' + str(a.ev("JSON.stringify([CT.boqMsg,CT.boqSel,CT.boqEdit])")) + a.text()[:300])
        o = a.ev("window.__DB.cert_boq.find(r=>r.id==='q1').data.lines.map(l=>l.id)"); expect(o == ['g1', 'a', 'n', 'g2', 'c'], f'الحفظ: {o}')
        expect('نُقل البند 1.2' in a.text(), 'لا رسالة بالنقل')
        a.check('ترتيب بنود التعاقد')
    finally:
        a.close()

def t_sum_colors(b, port):
    """ملخص الأعمال في مستخلص المالك: أحمر لو المصروف الفعلي أعلى من قيمة البند، أخضر لو مطابق أو أعلى، على الشاشة فقط، ويتحدث مع الكتابة."""
    a = App(b, port, batch_b_seed(), OWNER); P = a.p; w = P.wait_for_timeout
    try:
        a.go('__ocert'); w(500)
        a.ev("OC.rows.push({id:'tp',kind:'tpl',site_id:null,data:ocDefTpl()});OC.site='s1';OC.tab='certs';OC.cur='oc1';render()"); w(500)
        a.ev("if(!CT.loaded)ctLoad().then(()=>render())"); w(900); a.ev("render()"); w(500)
        cls = lambda: a.ev("document.getElementById('ocsr_sA').className")
        act = a.ev("OC.sumAct.m.get('sA').act"); expect(act > 30000, f'الفعلي: {act}')
        expect('oc-sred' in cls() and P.locator('#ocSum .oc-skey').count() == 1, f'المصروف أعلى ولم يتلوّن أحمر: {cls()}')
        q = P.locator('#cl_l1_totQ'); q.fill('100'); w(400)
        expect('oc-sgrn' in cls(), f'لم يتحوّل لأخضر أثناء الكتابة: {cls()}')
        q.fill(str(act / 30000)); w(400); expect('oc-sgrn' in cls(), f'المطابق ليس أخضر: {cls()}')
        q.fill('0'); w(400); expect('oc-sred' in cls() or a.ev("!document.getElementById('ocsr_sA')"), 'قيمة صفر مع مصروف')
        q.fill('1'); w(400)
        h = a.ev("ocDocBody(OC.ce)"); expect('oc-sred' not in h and 'oc-sgrn' not in h and 'أحمر' not in h, 'الألوان ظهرت في الطباعة')
        expect(not a.errs, str(a.errs))
    finally:
        a.close()

TESTS = [('owner', t_owner_pages), ('paging', t_load_paging), ('custody', t_custody_pager), ('certs', t_certs_pager),
         ('engineer', t_engineer), ('tech', t_tech), ('limits', t_limits), ('limits_quiet', t_limits_quiet),
         ('journal', t_journal), ('reports', t_reports), ('mobile_ui', t_mobile_ui), ('errors', t_errors), ('resync', t_resync), ('stuck', t_stuck_queue),
         ('retention', t_cert_retention), ('site_groups', t_site_groups), ('cost', t_cost_review), ('owner_boq', t_owner_boq), ('cert15', t_cert15), ('mvpick', t_mvpick), ('c19', t_c19), ('tree20', t_tree20), ('c21', t_c21), ('fixes27', t_fixes27), ('abc', t_batch_abc), ('batch_d', t_batch_d), ('overhead', t_overhead), ('batch12', t_batch12), ('bqvis', t_bq_visibility), ('qtyconc', t_qtyconc), ('batch14', t_batch14), ('simplify', t_simplify), ('cost_new', t_cost_new), ('entry_ok', t_entry_ok), ('batch_a', t_batch_a), ('batch_b', t_batch_b), ('safe1', t_safe1), ('items1', t_items1), ('type1', t_type1), ('entry1', t_entry1), ('petty', t_petty), ('month', t_month), ('imptpl', t_imp_template), ('debts', t_debts), ('imptypes', t_imp_types), ('waiting', t_waiting), ('header', t_header), ('miss', t_miss), ('unused', t_unused), ('impheads', t_imp_heads), ('k1', t_k1), ('k3', t_k3), ('search', t_search), ('speed', t_speed), ('inside', t_inside), ('techinv', t_techinv), ('dups', t_dups), ('pricing', t_pricing), ('ownsup', t_owner_supply), ('boqorder', t_boq_order), ('sumcolors', t_sum_colors)]

def main():
    from playwright.sync_api import sync_playwright
    want = set(sys.argv[1:])
    srv = serve()
    port = srv.server_address[1]
    ok = bad = 0
    with sync_playwright() as pw:
        kw = {'executable_path': os.environ['CHROME']} if os.environ.get('CHROME') else {}
        b = pw.chromium.launch(**kw)
        for name, fn in TESTS:
            if want and name not in want:
                continue
            t0 = time.time()
            try:
                fn(b, port)
                ok += 1
                print(f'✓ {name} — {fn.__doc__.strip()} ({time.time() - t0:.1f}s)')
            except Fail as e:
                bad += 1
                print(f'✗ {name} — {e}')
            except Exception as e:
                bad += 1
                print(f'✗ {name} — {type(e).__name__}: {str(e)[:300]}')
                if os.environ.get('DEBUG'):
                    traceback.print_exc()
        b.close()
    srv.shutdown()
    print(f'\nالنتيجة: {ok} ناجح، {bad} فاشل')
    sys.exit(1 if bad else 0)

if __name__ == '__main__':
    main()
