"""Build isolated, fictional data for capture_golden.cjs; never touches user stores."""
from __future__ import annotations
import hashlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from openpyxl import Workbook
from backend.analyzer import analyze_workbook, inspect_workbook
from backend.history_store import HistoryStore
from backend.profit import compute_profit
from backend.profit_store import ProfitStore
from backend.price_store import PriceStore


def seed(target: Path):
    fixture_path = ROOT / 'docs/设计/golden/fixture/input.json'
    fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
    target.mkdir(parents=True, exist_ok=False)
    data = target / 'data'
    inputs = target / 'inputs'
    inputs.mkdir()
    export = target / 'exports'
    export.mkdir()
    workbook = Workbook()
    workbook.remove(workbook.active)
    headers = {
        '月计划': ['商品ID', '商品名称', '月计划', '期初小单位'],
        '商品主档': ['商品ID', '商品名称', '箱规', '到岸价（小单位）', '到岸价（大单位）'],
        '库存表': ['商品ID', '商品名称', '仓库', '箱规', '库存小单位', '到岸价', '日期'],
        '销售明细': ['商品ID', '仓库', '日期', '数量', '到岸价', '供价'],
        '订单明细': ['商品ID', '仓库', '日期', '数量', '到岸价', '供价'],
        '在途库存表': ['商品ID', '仓库', '日期', '数量', '到岸价', '供价'],
    }
    for title, fields in headers.items():
        workbook.create_sheet(title).append(fields)
    first = date.fromisoformat(fixture['salesStart'])
    last = date.fromisoformat(fixture['asOf'])
    for i, p in enumerate(fixture['products']):
        workbook['月计划'].append([p['id'], p['name'], p['plan'], (p['stock'] + 100) / p['pack']])
        workbook['商品主档'].append([p['id'], p['name'], p['pack'], p['cost'], p['pack'] * p['cost']])
        for j, wh in enumerate(fixture['warehouses']):
            workbook['库存表'].append([p['id'], p['name'], wh, p['pack'], p['stock'] * (0.6 if j == 0 else 0.4), p['cost'], fixture['asOf']])
            for n in range((last-first).days+1):
                day = (first+timedelta(days=n)).isoformat()
                qty = p['daily'] + n % 4 + j * 2
                workbook['销售明细'].append([p['id'], wh, day, qty, p['cost'], p['quote']])
                workbook['订单明细'].append([p['id'], wh, day, qty, p['cost'], p['quote']])
            if i < 3:
                workbook['在途库存表'].append([p['id'], wh, fixture['asOf'], 2+i, p['pack']*p['cost'], p['pack']*p['quote']])
    path = inputs / '黄金样例-虚构经营.xlsx'
    workbook.save(path)
    workbook.close()
    config = inspect_workbook(path)['config']
    config.update(asOf=fixture['asOf'], period=fixture['period'], averageDays=7,
                  targetRate=.85, planBasis='orders_amount', inventoryComparable=True)
    config['mappings'].update({
        'summary': {'sheet':'月计划','headerRow':1,'columns':{'product':'A','name':'B','plan':'C','openingLarge':'D'}},
        'products': {'sheet':'商品主档','headerRow':1,'columns':{'product':'A','name':'B','pack':'C','basePrice':'D','basePriceLarge':'E'}},
        'inventory': {'sheet':'库存表','headerRow':1,'columns':{'product':'A','name':'B','warehouse':'C','pack':'D','stockSmall':'E','basePrice':'F','date':'G'}},
        'sales': {'sheet':'销售明细','headerRow':1,'columns':{'product':'A','warehouse':'B','date':'C','quantity':'D','basePrice':'E','supplyPrice':'F'}},
        'orders': {'sheet':'订单明细','headerRow':1,'columns':{'product':'A','warehouse':'B','date':'C','quantity':'D','basePrice':'E','supplyPrice':'F'}},
        'transit': {'sheet':'在途库存表','headerRow':1,'columns':{'product':'A','warehouse':'B','date':'C','quantity':'D','basePrice':'E','supplyPrice':'F'}},
    })
    result = analyze_workbook(path, config)
    result.update(id='202612020001', filename=path.name, generatedAt=fixture['clock'], appVersion='0.2.23', fictional=True,
                  sourceInfo={'path':str(path), 'filename':path.name, 'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    HistoryStore(data).save(result)
    sales = [{'layout':'settlement','product':p['id'],'name':p['name'],'date':fixture['asOf'],
        'metrics':{'商品数量':{'value':p['daily']*10},'商品货款总额':{'value':p['daily']*10*p['quote']},'已到账商家货款':{'value':p['daily']*10*p['quote']*.95}},
        'quotes':[{'value':p['quote']}]} for p in fixture['products']]
    after = [{'layout':'aftersales_summary','product':p['id'],'date':fixture['asOf'],
              'metrics':{'售后数':{'value':2},'售后货款':{'value':p['quote']*2}}} for p in fixture['products'][:2]]
    profit = compute_profit(sales, after, result['products'], fixture['period']+'-01', fixture['asOf'])
    store = ProfitStore(data/'利润核算.sqlite3')
    store.save(profit, {'fixture':fixture['fixtureId']})
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE profit_run SET id='202612020002',created_at=?", (fixture['clock'],))
    prices = PriceStore(data/'价格监控.sqlite3')
    for i, p in enumerate(fixture['products']):
        pid = prices.create_product({'url':f'https://mobile.yangkeduo.com/goods.html?goods_id={900000000000+i}',
            'url_key':f'golden-{i}', 'goods_id':str(900000000000+i), 'platform':'main', 'url_type':'goods',
            'title':p['name'], 'region':fixture['warehouses'][i%2].replace('示例仓',''), 'tags':'黄金样例,虚构', 'enabled':1,'status':'pending'})
        prices.mark_success(pid, {'status':'price_read','price':p['quote'],'priceType':'plain','title':p['name'],
            'goodsId':str(900000000000+i),'sourceType':'golden-fixture','soldOut':False})
        for k in range(5):
            value = p['quote'] + (k%3-1)*.2
            with sqlite3.connect(prices.path) as conn:
                conn.execute('INSERT INTO price_record(product_id,captured_at,price,price_type,source) VALUES(?,?,?,?,?)',
                    (pid,f'2026-11-{26+k:02d}T02:00:00+00:00',value,'plain','golden-fixture'))
        if i == 2:
            prices.mark_failure(pid, 'parse_failed', '虚构场景：最近一次解析失败，上次成功价格保留。')
    with sqlite3.connect(prices.path) as conn:
        conn.execute("UPDATE price_product SET updated_at=?,created_at=?,last_checked_at=?,last_success_at=?", (fixture['clock'],)*4)
        conn.execute("UPDATE price_record SET captured_at=? WHERE captured_at NOT LIKE '2026-11-%'", (fixture['clock'],))
    meta={'fixtureId':fixture['fixtureId'],'clock':fixture['clock'],'asOf':fixture['asOf'],
          'inputSha256':hashlib.sha256(fixture_path.read_bytes()).hexdigest(),'workbook':str(path),
          'data':str(data),'inputs':str(inputs),'export':str(export),'productCount':len(result['products']),
          'inventoryCount':len(result.get('inventory',{}).get('items',[])), 'profit':profit['summary']}
    (target/'fixture.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(meta,ensure_ascii=False))

if __name__ == '__main__':
    if sys.argv[1] == '--serve':
        # Only the test host receives this override; production modules stay unchanged.
        target = Path(sys.argv[2])
        from backend import price_reader
        price_reader.profile_dir = lambda: target / 'isolated-price-browser'
        import server
        raise SystemExit(server.main(['--port','0','--data-dir',str(target/'data'),
            '--original-dir',str(target/'inputs'),'--export-dir',str(target/'exports'),
            '--ready-file',str(target/'ready.json'),'--parent-stdin']))
    seed(Path(sys.argv[1]))
