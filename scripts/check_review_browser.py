"""Audit the compressed, planar-only review HTML in offline Chromium.

Use --out outside the project. --expected-data is the builder's independent
uncompressed JSON. Optional --reference-course and --reference-lesson compare
computed styles with the mechanical-drawing teaching templates.
"""
import argparse
import base64
import gzip
import hashlib
import json
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
INSTRUMENT = r"""
(() => {
  window.__canvasAudit={};const p=CanvasRenderingContext2D.prototype;
  const wanted=new Set(['motion-canvas','inverse-canvas']),clear=p.clearRect;
  p.clearRect=function(...a){if(wanted.has(this.canvas.id))window.__canvasAudit[this.canvas.id]={labels:[],clipped:[]};return clear.apply(this,a)};
  function xy(c,x,y){const t=c.getTransform(),r=c.canvas.getBoundingClientRect();return [(t.a*x+t.c*y+t.e)*r.width/c.canvas.width,(t.b*x+t.d*y+t.f)*r.height/c.canvas.height]}
  function box(c,b){const q=[[b[0],b[1]],[b[2],b[1]],[b[0],b[3]],[b[2],b[3]]].map(v=>xy(c,...v));return [Math.min(...q.map(v=>v[0])),Math.min(...q.map(v=>v[1])),Math.max(...q.map(v=>v[0])),Math.max(...q.map(v=>v[1]))]}
  function record(c,b,k){if(!wanted.has(c.canvas.id))return;const e=window.__canvasAudit[c.canvas.id],r=c.canvas.getBoundingClientRect();if(e&&(b[0]<-1||b[1]<-1||b[2]>r.width+1||b[3]>r.height+1)&&e.clipped.length<40)e.clipped.push({kind:k,bounds:b,width:r.width,height:r.height})}
  for(const name of ['moveTo','lineTo']){const old=p[name];p[name]=function(x,y){if(wanted.has(this.canvas.id)){const q=xy(this,x,y);record(this,[q[0],q[1],q[0],q[1]],name)}return old.call(this,x,y)}}
  const arc=p.arc;p.arc=function(x,y,r,...a){if(wanted.has(this.canvas.id))record(this,box(this,[x-r,y-r,x+r,y+r]),'arc');return arc.call(this,x,y,r,...a)};
  const text=p.fillText;p.fillText=function(s,x,y,...a){if(wanted.has(this.canvas.id)){const m=this.measureText(s),b=box(this,[x-m.actualBoundingBoxLeft,y-m.actualBoundingBoxAscent,x+m.actualBoundingBoxRight,y+m.actualBoundingBoxDescent]);record(this,b,'text');const e=window.__canvasAudit[this.canvas.id];if(e)e.labels.push({text:s,bounds:b})}return text.call(this,s,x,y,...a)};
})();
"""
DECODE_HOOK = r"""
(() => {
  window.__decodeAudit={native:0,pako:0,nativeAvailable:typeof DecompressionStream==='function'};
  const Native=window.DecompressionStream;
  if(FORCE_FALLBACK)Object.defineProperty(window,'DecompressionStream',{value:undefined,configurable:true});
  else if(Native)window.DecompressionStream=class extends Native {constructor(...a){super(...a);window.__decodeAudit.native++}};
  let value;
  function wrap(p){if(p)for(const key of ['Inflate','inflate','ungzip']){const fn=p[key];if(typeof fn==='function'&&!fn.__audit){const wrapper=function(...a){window.__decodeAudit.pako++;return key==='Inflate'?Reflect.construct(fn,a,new.target||fn):fn.apply(this,a)};Object.setPrototypeOf(wrapper,fn);if(key==='Inflate')wrapper.prototype=fn.prototype;wrapper.__audit=true;p[key]=wrapper}}return p}
  Object.defineProperty(window,'pako',{configurable:true,get(){return wrap(value)},set(v){value=v}});
})();
"""
STYLE = r"""() => {
  const root=getComputedStyle(document.documentElement),body=getComputedStyle(document.body);
  const main=document.querySelector('main.course,main.page,main')||document.body;
  const pick=s=>{const e=document.querySelector(s);if(!e)return null;const c=getComputedStyle(e),r=e.getBoundingClientRect();return {height:r.height,width:r.width,fontSize:parseFloat(c.fontSize),fontFamily:c.fontFamily,background:c.backgroundColor,color:c.color,radius:c.borderRadius}};
  return {background:body.backgroundColor,fontSize:parseFloat(body.fontSize),fontFamily:body.fontFamily,
    page:root.getPropertyValue('--page').trim(),paper:root.getPropertyValue('--paper').trim(),blue:root.getPropertyValue('--blue').trim(),
    mainWidth:main.getBoundingClientRect().width,caseSelect:pick('#case-select'),previous:pick('#case-prev'),
    next:pick('#case-next'),card:pick('.chooser,.drawing-card,.card'),play:pick('#play,.play-button')};
}"""


class DataScript(HTMLParser):
    def __init__(self):
        super().__init__(); self.active = False; self.parts = []

    def handle_starttag(self, tag, attrs):
        self.active = tag == 'script' and dict(attrs).get('id') == 'review-data'

    def handle_endtag(self, tag):
        if tag == 'script':
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.parts.append(data)


def assert_exact(expected, actual, path='$'):
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or set(expected) != set(actual):
            raise AssertionError(path + ': object keys differ')
        for key, value in expected.items():
            assert_exact(value, actual[key], path+'.'+key)
    elif isinstance(expected, list):
        if not isinstance(actual, list) or len(expected) != len(actual):
            raise AssertionError(path + ': array length differs')
        for i, (a, b) in enumerate(zip(expected, actual)):
            assert_exact(a, b, path+'['+str(i)+']')
    elif isinstance(expected, bool) or expected is None or isinstance(expected, str):
        if type(expected) is not type(actual) or expected != actual:
            raise AssertionError(path + ': scalar differs')
    elif isinstance(actual, bool) or expected != actual:
        raise AssertionError(path + ': numeric value differs')


def maximum_difference(expected, actual):
    if isinstance(expected, dict):
        if set(expected) != set(actual):
            raise AssertionError('pose fields differ')
        return max((maximum_difference(v, actual[k]) for k, v in expected.items()), default=0)
    if isinstance(expected, list):
        if len(expected) != len(actual):
            raise AssertionError('pose array length differs')
        return max((maximum_difference(a, b) for a, b in zip(expected, actual)), default=0)
    return abs(float(expected)-float(actual))


def read_data(args, report):
    source = args.html.read_text(encoding='utf-8')
    parser = DataScript(); parser.feed(source)
    envelope = json.loads(''.join(parser.parts))
    assert envelope['schema_version'] == 1 and envelope['encoding'] == 'gzip-base64'
    packed = base64.b64decode(envelope['payload'], validate=True)
    raw = gzip.decompress(packed)
    assert len(packed) == envelope['gzip_bytes'] and len(raw) == envelope['raw_bytes']
    assert hashlib.sha256(raw).hexdigest() == envelope['sha256']
    catalog = json.loads(raw)
    if args.expected_data:
        assert_exact(json.loads(args.expected_data.read_text(encoding='utf-8')), catalog)
    report['compression'] = {'encoding': envelope['encoding'], 'raw_bytes': len(raw), 'gzip_bytes': len(packed),
                             'raw_sha256': envelope['sha256'], 'independent_python_gzip': True,
                             'expected_data_compared': bool(args.expected_data)}
    forbidden = ['CadRenderer', 'view-solid', 'view-front', 'setView', 'mountZ', 'maxZ', '立体', '三维', '等轴测']
    found = [word for word in forbidden if word in source]
    assert not found, 'Removed presentation code remains: '+', '.join(found)
    return envelope, catalog


def launch_browser(playwright, explicit):
    candidates = [str(explicit)] if explicit else [playwright.chromium.executable_path] + [shutil.which(n) for n in
                    ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable')]
    failures = []
    for path in dict.fromkeys(v for v in candidates if v and Path(v).is_file()):
        try:
            return playwright.chromium.launch(executable_path=path, headless=True, args=['--no-sandbox']), path
        except Exception as error:
            failures.append(path+': '+str(error))
    raise RuntimeError('No working Chromium. Pass --browser /path/to/chromium. '+ '\n'.join(failures))


def check_style(page, width, reference):
    actual = page.evaluate(STYLE)
    assert actual['background'] == 'rgb(245, 245, 247)', actual
    assert actual['fontSize'] == 16 and actual['blue'].lower() == '#0071e3', actual
    assert abs(actual['mainWidth']-min(1200, width)) < 1, actual
    assert actual['caseSelect']['height'] >= 47.9 and actual['caseSelect']['fontSize'] == 16
    assert actual['caseSelect']['background'] == 'rgb(255, 255, 255)'
    assert actual['card']['background'] == 'rgb(255, 255, 255)'
    for key in ('previous', 'next'):
        assert actual[key]['height'] >= 43.9 and actual[key]['fontSize'] == 16
    if reference:
        assert actual['fontFamily'] == reference['fontFamily'], (actual, reference)
        assert actual['background'] == reference['background'] and actual['blue'] == reference['blue']
        for key in ('caseSelect', 'previous', 'next'):
            for property_name in ('fontSize', 'fontFamily', 'background', 'color', 'radius'):
                assert actual[key][property_name] == reference[key][property_name], (key, property_name, actual[key], reference[key])
    return actual


def resize(page, width, height):
    if page.viewport_size == {'width': width, 'height': height}:
        return
    before = page.evaluate('LinkageReview.getState().drawCount')
    page.set_viewport_size({'width': width, 'height': height})
    page.wait_for_function('n=>LinkageReview.getState().drawCount>n',arg=before)
    page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')


def set_maximized(page, desired):
    if page.evaluate("document.body.classList.contains('maximized')") != desired:
        before = page.evaluate('LinkageReview.getState().drawCount')
        page.locator('#toggle-maximize').click()
        page.wait_for_function("v=>document.body.classList.contains('maximized')===v",arg=desired)
        page.wait_for_function('n=>LinkageReview.getState().drawCount>n',arg=before)


def maximized_layout(page):
    result = page.evaluate('''()=>{
      function rect(selector){const e=document.querySelector(selector);if(!e||!e.getClientRects().length)return null;
        const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom}}
      return {width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth,
        scrollHeight:document.documentElement.scrollHeight,main:rect('main.course'),card:rect('.motion-card'),
        canvas:rect('#canvas-grid'),header:rect('.motion-card .panel-header'),transport:rect('.transport'),legend:rect('#legend'),
        controls:['case-select','case-prev','case-next','play','angle-slider','angle-value','fit-view','toggle-maximize','toggle-inspector','toggle-options']
          .map(id=>({id,rect:rect('#'+id)}))};
    }''')
    width, height = result['width'], result['height']; main, card, canvas = (result[k] for k in ('main','card','canvas'))
    assert main and abs(main['x']) <= 1 and abs(main['y']) <= 1, result
    assert abs(main['width']-width) <= 1 and abs(main['height']-height) <= 1, result
    assert result['scrollWidth'] <= width+1 and result['scrollHeight'] <= height+1, result
    assert card and card['width'] >= width-32 and card['bottom'] >= height-24, result
    assert canvas and canvas['width'] >= card['width']-4 and canvas['height'] > 0, result
    occupied = canvas['height']+sum((result[k] or {}).get('height',0) for k in ('header','transport','legend'))
    assert card['height']-occupied <= 24, result
    for control in result['controls']:
        r = control['rect']
        assert r and r['width'] > 0 and r['height'] > 0 and r['x'] >= -1 and r['y'] >= -1 and r['right'] <= width+1 and r['bottom'] <= height+1, control
    return result


def audit_case(page, case, mode, report, presentation):
    page.evaluate('id=>LinkageReview.selectCase(id)', case['id'])
    rows = page.evaluate('''samples=>samples.map(sample=>{LinkageReview.setAngle(sample.theta);return {
      theta:sample.theta,state:LinkageReview.getState(),canvas:JSON.parse(JSON.stringify(window.__canvasAudit)),
      visible:[...document.querySelectorAll('#motion-canvas,#inverse-canvas')].filter(e=>e.getClientRects().length).map(e=>e.id),
      fatal:document.querySelector('#fatal').hidden?null:document.querySelector('#fatal').textContent}})''', case['reference_samples'])
    largest, clips, overlaps = 0, [], []
    for row, sample in zip(rows, case['reference_samples']):
        expected = sample['points'] if case['kind'] == 'linkage' else sample['pose']
        actual = row['state']['points'] if case['kind'] == 'linkage' else row['state']['camPose']
        largest = max(largest, maximum_difference(expected, actual))
        assert 'iso' not in row['state'] and row['fatal'] is None, row
        for canvas, data in row['canvas'].items():
            if canvas not in row['visible']:
                continue
            if data['clipped']:
                clips.append({'canvas': canvas, 'angle': row['theta'], 'geometry': data['clipped']})
            for i, a in enumerate(data['labels']):
                for b in data['labels'][:i]:
                    x = min(a['bounds'][2], b['bounds'][2])-max(a['bounds'][0], b['bounds'][0])
                    y = min(a['bounds'][3], b['bounds'][3])-max(a['bounds'][1], b['bounds'][1])
                    if x > 1 and y > 1:
                        overlaps.append({'canvas': canvas, 'angle': row['theta'], 'labels': [a['text'], b['text']]})
    layout = page.evaluate('''()=>({width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth,
      smallTargets:[...document.querySelectorAll('button,select,summary,label.check-field,label.aux-control,input:not([type=checkbox])')]
        .filter(e=>e.getClientRects().length&&!e.disabled).map(e=>({id:e.id,height:e.getBoundingClientRect().height})).filter(e=>e.height<43.9),
      smallFonts:[...document.querySelectorAll('button,input,select,.subtitle,.case-description')]
        .filter(e=>e.getClientRects().length).map(e=>({id:e.id,size:parseFloat(getComputedStyle(e).fontSize)})).filter(e=>e.size<16)})''')
    detail = {'id':case['id'],'mode':mode,'presentation':presentation,'reference_pose_checks':len(rows),
              'maximum_difference':largest,'clips':clips,'label_overlaps':overlaps,**layout}
    report['cases'].append(detail)
    assert largest < 1e-8 and not clips and not overlaps, detail
    assert layout['scrollWidth'] <= layout['width']+1 and not layout['smallTargets'] and not layout['smallFonts'], detail
    assert case['playable'] or page.locator('#play').is_disabled(), case['id']
    if presentation == 'maximized':
        detail['window_layout'] = maximized_layout(page)


def audit_cases(page, catalog, args, mode, report, reference):
    cases = catalog['cases']
    for presentation, sizes in [('maximized',[(1440,900),(360,800)]),('normal',[(1440,1100),(360,900)])]:
        set_maximized(page,presentation == 'maximized')
        for width,height in sizes:
            resize(page,width,height)
            if presentation == 'normal':
                report['styles'].append({'mode':mode,'width':width,'computed':check_style(page,width,reference)})
            for case in cases:
                audit_case(page,case,mode,report,presentation)
            if mode == 'native':
                choices = [('slotted_lever',90),('slider_30',90),('klann',120)]
                cam = next((c for c in cases if c['kind'] == 'cam' and c.get('primary')),None)
                if cam: choices.append((cam['id'],240))
                for case_id,angle in choices:
                    if case_id not in [c['id'] for c in cases]: continue
                    page.evaluate('([id,a])=>{LinkageReview.selectCase(id);LinkageReview.setAngle(a)}',[case_id,angle])
                    target = args.out/f'review-{presentation}-{width}x{height}-{case_id}.png'
                    if presentation == 'maximized': page.screenshot(path=str(target))
                    else: page.locator('#case-body').screenshot(path=str(target))
                    report['screenshots'].append(str(target))
            print(json.dumps({'stage':'cases_checked','mode':mode,'presentation':presentation,'width':width,'height':height,'cases':len(cases)}),flush=True)


def audit_controls(page, catalog, args, mode, report):
    cases = catalog['cases']; page.set_viewport_size({'width': 1440, 'height': 1100})
    linkage = next((c for c in cases if c['id'] == 'klann'), next(c for c in cases if c['kind'] == 'linkage'))
    select = lambda name: page.evaluate('id=>LinkageReview.selectCase(id)', name)
    state = lambda: page.evaluate('LinkageReview.getState()')
    def checked(name, action):
        details = action(); report['controls'].append({'mode': mode, 'name': name, 'passed': True, 'details': details})
    select(linkage['id']); page.evaluate('LinkageReview.setAngle(0)')
    def playback():
        page.locator('#step-next').click(); assert abs(state()['theta']-1.2) < 1e-12
        page.locator('#step-back').click(); assert state()['theta'] == 0
        page.locator('#angle-slider').fill('123.4'); assert abs(state()['theta']-123.4) < 1e-8
        page.locator('#speed').select_option('2'); page.locator('#play').click(); start = state()['theta']
        page.wait_for_function('a=>LinkageReview.getState().theta>a+12', arg=start, timeout=4000)
        page.locator('#play').click(); paused = state()['theta']; page.wait_for_timeout(100)
        assert state()['theta'] == paused and not state()['playing']
        page.locator('#speed').select_option('0.25'); page.locator('#play').click(); start = state()['theta']
        page.wait_for_function('a=>LinkageReview.getState().theta>a', arg=start, timeout=4000)
        page.locator('#play').click(); page.locator('#speed').select_option('1')
        page.locator('#reset').click(); assert state()['theta'] == 0
        return {'step': 1.2, 'angle': 123.4, 'speeds': [2, .25], 'pause_holds': True}
    checked('step / angle / playback / speed / replay', playback)
    def toggles():
        guide = next((c for c in cases if c['id'] == 'slider_0'), next(c for c in cases if c['kind'] == 'linkage' and c['model'].get('guides')))
        select(guide['id']); page.evaluate('LinkageReview.setAngle(90)'); pose = state()['points']
        for key in ('show-trace', 'show-labels', 'show-guides', 'show-joints', 'show-grid'):
            element = page.locator('#'+key); before = page.locator('#motion-canvas').screenshot(); was = element.is_checked()
            element.set_checked(not was); assert page.locator('#motion-canvas').screenshot() != before, key
            assert state()['points'] == pose; element.set_checked(was)
        return {'all_five_toggles_change_pixels': True, 'solved_points_unchanged': True}
    checked('trace / point names / guides / joints / grid', toggles)
    def zoom():
        page.locator('#zoom-in').click(); assert abs(state()['zoom']-1.2) < 1e-10
        page.locator('#zoom-out').click(); assert abs(state()['zoom']-1) < 1e-10
        canvas = page.locator('#motion-canvas'); canvas.scroll_into_view_if_needed(); b = canvas.bounding_box()
        x, y = b['x']+b['width']/2, b['y']+b['height']/2
        page.mouse.move(x,y); page.mouse.down(); page.mouse.move(x+35,y+20,steps=4); page.mouse.up()
        assert abs(state()['pan'][0]-35) < 1 and abs(state()['pan'][1]-20) < 1
        page.mouse.wheel(0,-180); page.wait_for_function('LinkageReview.getState().zoom>1.1')
        page.locator('#fit-view').click(); assert state()['zoom'] == 1 and state()['pan'] == [0,0]
        return {'drag_delta': [35,20], 'wheel_and_fit': True}
    checked('zoom / drag / wheel / fit', zoom)
    def filters():
        page.locator('#category-select').select_option(''); page.locator('#case-search').fill(linkage['title'])
        assert linkage['id'] in state()['visibleCases']
        page.locator('#case-search').fill('does-not-exist-9384'); assert page.locator('#empty').is_visible()
        assert page.locator('#case-select').is_disabled(); page.locator('#case-search').fill('')
        assert len(state()['visibleCases']) == sum(bool(c.get('primary')) for c in cases)
        boundary = next(c for c in cases if not c.get('primary'))
        page.locator('#category-select').select_option(boundary['category'])
        assert len(state()['visibleCases']) == sum(c['category'] == boundary['category'] for c in cases)
        page.locator('#category-select').select_option(''); select(linkage['id'])
        before = state()['caseId'] if 'caseId' in state() else page.locator('#case-select').input_value()
        page.locator('#case-next').click(); after = page.locator('#case-select').input_value(); assert after != before
        page.locator('#case-prev').click(); assert page.locator('#case-select').input_value() == before
        return {'search_empty_category_and_case_navigation': True}
    checked('search / categories / case navigation', filters)
    def observation():
        select(linkage['id']); point = next(iter(linkage['model']['fixed']))
        page.locator('#point-select').select_option(point); assert state()['point'] == point
        page.locator('#component-select').select_option('x'); assert state()['component'] == 'x'
        page.locator('#point-select').select_option(linkage['default_point'])
        return {'point': point, 'component': 'x'}
    checked('observation selectors', observation)
    def downloads():
        box = page.locator('details.card').nth(1)
        if not box.evaluate('e=>e.open'):
            box.locator('summary').click()
        rows = []
        for button, kind in [('download-model','model'),('download-coordinates','coordinates'),('download-report','report')]:
            with page.expect_download() as event:
                page.locator('#'+button).click()
            item = event.value; target = args.out/(mode+'-'+Path(item.suggested_filename).name); item.save_as(str(target))
            data = json.loads(target.read_text())
            if kind == 'model': assert 'fixed' in data and 'plan' in data
            elif kind == 'coordinates': assert {r['theta_deg'] for r in data['coordinates']} == set(range(0,361,10))
            else: assert data['report']['passed'] is True
            rows.append({'kind':kind,'bytes':target.stat().st_size})
        return rows
    checked('model / coordinates / evidence downloads', downloads)
    def diagnostics():
        page.locator('#tab-audit').click(); assert page.locator('#audit-panel').is_visible()
        assert page.locator('#test-table tr').count() == catalog['test_report']['total']
        page.locator('#coverage-table button').first.click(); assert page.locator('#explore-panel').is_visible()
        disabled = [c for c in cases if not c['playable']]
        for case in disabled:
            select(case['id']); page.evaluate('LinkageReview.play()'); assert not state()['playing']
            assert page.locator('#play').is_disabled()
            if case.get('config',{}).get('law',{}).get('type') == 'jump-test':
                page.locator('#angle-slider').fill('100.1'); assert state()['camPose']['stroke'] == 10
                page.locator('#angle-slider').fill('100'); assert state()['camPose']['stroke'] == 0
        return {'disabled': [c['id'] for c in disabled], 'test_rows': catalog['test_report']['total']}
    checked('audit navigation / jump diagnostic disabled', diagnostics)


def audit_decode(page, envelope, expected, mode, report):
    assert_exact(expected, page.evaluate('LinkageReview.catalog'))
    boot = page.evaluate('window.__decodeAudit')
    if mode == 'native':
        assert boot['nativeAvailable'] and boot['native'] > 0, boot
    else:
        assert boot['native'] == 0 and boot['pako'] > 0, boot
    explicit = page.evaluate('async a=>await ReviewData.decode(a.envelope,{forceFallback:a.fallback})',
                             {'envelope': envelope, 'fallback': mode == 'fallback'})
    assert_exact(expected, explicit)
    results = page.evaluate('''async a=>{
      const bytes=Uint8Array.from(atob(a.envelope.payload),c=>c.charCodeAt(0));bytes[bytes.length-8]^=1;
      const damagedGzip=btoa(Array.from(bytes,c=>String.fromCharCode(c)).join(''));
      const damaged=[{...a.envelope,payload:'invalid!'}, {...a.envelope,sha256:'0'.repeat(64)},
        {...a.envelope,raw_bytes:a.envelope.raw_bytes+1}, {...a.envelope,payload:damagedGzip}];const rows=[];
      for(const value of damaged){try{await ReviewData.decode(value,{forceFallback:a.fallback});rows.push({rejected:false})}
        catch(e){rows.push({rejected:true,name:e.name,message:String(e.message),successInfo:ReviewData.getInfo()})}}
      return rows;
    }''', {'envelope': envelope, 'fallback': mode == 'fallback'})
    assert all(r['rejected'] and r['message'] and r['successInfo'] is None for r in results), results
    report['decode_paths'].append({'mode': mode, 'boot': boot, 'all_fields_equal': True, 'damaged_payloads': results})


def audit_assemblies(page, mode, report):
    rows = page.evaluate('''()=>LinkageReview.catalog.cases.filter(c=>c.kind==='linkage').map(c=>{
      LinkageReview.selectCase(c.id);return {id:c.id,presentation:c.presentation||{},assembly:LinkageReview.getAssembly()};
    })''')
    for row in rows:
        plan, presentation = row['assembly'], row['presentation']
        materials = set(presentation.get('material_points', []))
        assert set(plan['materials']) == materials
        assert not materials.intersection(j['name'] for j in plan['joints']), row['id']+': material point has an R joint'
        for group in presentation.get('rigid_groups', []):
            assert any(b['rigid'] and set(b['members']) == set(group) for b in plan['bodies']), row['id']
        for guide in plan['guides']:
            definition = guide['model']
            assert any(j['name'] == definition['point'] and guide['id'] in j['bodies'] for j in plan['joints'])
            if 'origin_point' in definition:
                host = next(b for b in plan['bodies'] if b['id'] == guide['host'])
                assert definition['point'] not in host['members'], row['id']+': slider made rigid with moving guide'
                assert definition['origin_point'] in host['members'] and definition['through_point'] in host['members']
        assert not re.search(r'"(?:z|mountZ|maxZ|pointZ)"\s*:', json.dumps(plan)), row['id']+': depth layers remain'
    report.setdefault('assembly_checks', []).append({'mode':mode,'cases':rows})
    report['controls'].append({'mode':mode,'name':'planar assembly ownership / material points / moving guides','passed':True,'cases':len(rows)})
    cams = page.evaluate('''()=>{
      const inputs=LinkageReview.catalog.cases.filter(c=>c.kind==='cam').map(c=>({id:c.id,config:c.config,synthetic:false}));
      for(const offset of [0,-10,10])for(const direction of ['clockwise','counterclockwise'])inputs.push({
        id:'independent-100mm-'+offset+'-'+direction,synthetic:true,config:{base_radius:40,offset,direction,
          law:{type:'harmonic',lift:100,rise:180,high_dwell:30,return:90,low_dwell:60}}});
      return inputs.map(c=>{const assembly=PlanarRenderer.camAssembly(c.config,CamSolver.profile(c.config,.1));
        let lower=Infinity,upper=Infinity,minTip=Infinity,maxTip=-Infinity;
        for(let i=0;i<=3600;i++){const y=CamSolver.pose(c.config,i/10).tip[1];minTip=Math.min(minTip,y);maxTip=Math.max(maxTip,y);
          lower=Math.min(lower,assembly.low-(y+8));upper=Math.min(upper,y+assembly.rodEnd-assembly.high)}
        return {id:c.id,synthetic:c.synthetic,samples:3601,assembly,min_tip:minTip,max_tip:maxTip,lower_margin:lower,upper_margin:upper};});
    }''')
    for row in cams:
        assert row['lower_margin'] >= -1e-9 and row['upper_margin'] >= -1e-9, row
        assert abs(row['min_tip']-row['assembly']['tipMin']) < 1e-8, row
        assert abs(row['max_tip']-row['assembly']['tipMax']) < 1e-8, row
    report.setdefault('cam_engagement_checks', []).append({'mode':mode,'cases':cams})
    report['controls'].append({'mode':mode,'name':'full-cycle cam engagement / independent 100mm lift','passed':True,
                               'catalog_cases':sum(not c['synthetic'] for c in cams),'independent_cases':sum(c['synthetic'] for c in cams)})


def run_audit(args, report):
    from playwright.sync_api import sync_playwright
    envelope, expected = read_data(args, report)
    with sync_playwright() as playwright:
        browser, executable = launch_browser(playwright, args.browser)
        report['environment'].update({'browser': executable, 'browser_version': browser.version})
        reference = None
        for key, path in [('course', args.reference_course), ('lesson', args.reference_lesson)]:
            if path:
                context = browser.new_context(offline=True, viewport={'width':1440,'height':1100})
                page = context.new_page(); page.goto(path.as_uri(),wait_until='load')
                # Empty source templates disable navigation because no lesson
                # catalog was injected. Compare their enabled CSS state with
                # the populated review, preserving disabled styles elsewhere.
                page.evaluate("()=>document.querySelectorAll('#case-select,#case-prev,#case-next').forEach(e=>e.disabled=false)")
                measured = page.evaluate(STYLE); report['reference_styles'][key] = {'path':str(path),'computed':measured}
                if key == 'course': reference = measured
                context.close()
        for mode in ['native', 'fallback']:
            context = browser.new_context(offline=True, viewport={'width':1440,'height':1100}, accept_downloads=True)
            context.add_init_script(INSTRUMENT)
            context.add_init_script(DECODE_HOOK.replace('FORCE_FALLBACK', 'true' if mode == 'fallback' else 'false'))
            page = context.new_page(); requests, errors, console = [], [], []
            page.on('request', lambda r: requests.append(r.url) if r.url.startswith(('http://','https://')) else None)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('console', lambda m: console.append(m.text) if m.type == 'error' else None)
            page.goto(args.html.as_uri(),wait_until='load')
            page.wait_for_function('window.LinkageReview && LinkageReview.getState().drawCount>0',timeout=20000)
            assert page.evaluate("typeof LinkageReview.setView==='undefined'&&typeof CadRenderer==='undefined'&&!!window.PlanarRenderer")
            assert page.locator('#view-solid,#view-front').count() == 0
            audit_decode(page, envelope, expected, mode, report)
            catalog = page.evaluate('LinkageReview.catalog'); assert catalog['cases']
            assert catalog['counts']['primary'] == sum(bool(c.get('primary')) for c in catalog['cases'])
            assert catalog['counts']['diagnostics'] == sum(not c.get('primary') for c in catalog['cases'])
            report['case_ids'] = [c['id'] for c in catalog['cases']]
            report['embedded_test_report'] = {'total': catalog['test_report']['total'], 'passed': catalog['test_report']['passed']}
            audit_cases(page, catalog, args, mode, report, reference)
            audit_controls(page, catalog, args, mode, report)
            audit_assemblies(page, mode, report)
            # A damaged embedded payload must also fail clearly at page startup.
            corrupt = dict(envelope); packed = bytearray(base64.b64decode(corrupt['payload'])); packed[-8] ^= 1
            corrupt['payload'] = base64.b64encode(packed).decode('ascii')
            source = args.html.read_text(encoding='utf-8')
            fixture = args.out/'corrupt-data.html'
            broken, replaced = re.subn(r'(<script\b[^>]*\bid="review-data"[^>]*>)[\s\S]*?(</script>)',
                                      lambda m: m[1]+json.dumps(corrupt,ensure_ascii=False)+m[2], source, count=1)
            assert replaced == 1
            fixture.write_text(broken,encoding='utf-8'); bad_page = context.new_page()
            bad_page.on('request', lambda r: requests.append(r.url) if r.url.startswith(('http://','https://')) else None)
            bad_page.on('pageerror', lambda e: errors.append(str(e)))
            bad_page.goto(fixture.as_uri(),wait_until='load')
            bad_page.wait_for_function("document.querySelector('#fatal')&&!document.querySelector('#fatal').hidden")
            failure = bad_page.locator('#fatal').inner_text()
            assert '案例未能载入' in failure and not bad_page.locator('#explore-panel').is_visible(), failure
            assert bad_page.evaluate("typeof LinkageReview==='undefined'"), 'Corrupt startup exposed a working application'
            report.setdefault('corrupt_startup',[]).append({'mode':mode,'fatal':failure,'application_unavailable':True})
            bad_page.close()
            report['runtime_checks'].append({'mode':mode,'network_requests':requests,'page_errors':errors,'console_errors':console})
            assert not requests and not errors and not console, report['runtime_checks'][-1]
            context.close()
        browser.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html',type=Path,default=PROJECT/'assets/builtin/planar_linkages_review.html')
    parser.add_argument('--browser',type=Path)
    parser.add_argument('--expected-data',type=Path)
    parser.add_argument('--reference-course',type=Path)
    parser.add_argument('--reference-lesson',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args(argv)
    for key in ('html','browser','expected_data','reference_course','reference_lesson','out'):
        value = getattr(args,key)
        if value: setattr(args,key,value.expanduser().resolve())
    if not args.html.is_file(): parser.error('--html must name an existing HTML file')
    if args.out == PROJECT or PROJECT in args.out.parents: parser.error('--out must be outside the project')
    for key in ('expected_data','reference_course','reference_lesson'):
        value = getattr(args,key)
        if value and not value.is_file(): parser.error('--'+key.replace('_','-')+' must name an existing file')
    args.out.mkdir(parents=True,exist_ok=True); raw = args.html.read_bytes()
    report = {'html':str(args.html),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),
              'environment':{'offline':True,'scheme':'file://'},'issues':[],'cases':[],'controls':[],
              'screenshots':[],'styles':[],'reference_styles':{},'decode_paths':[],'runtime_checks':[]}
    try:
        run_audit(args,report)
    except Exception as error:
        report['issues'].append({'type':type(error).__name__,'message':str(error)})
    report['passed'] = not report['issues']
    target = args.out/'browser-audit.json'; target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'case_checks':len(report['cases']),'controls':len(report['controls']),
                      'issues':report['issues'],'report':str(target)},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
