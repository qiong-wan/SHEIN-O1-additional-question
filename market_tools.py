"""公开市场工具：搜索服务摘要、参考汇率、官方日历；无单品反查。"""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import shutil
import subprocess
from urllib.parse import urlencode, urlsplit
from urllib.robotparser import RobotFileParser

import requests


def now():
    return datetime.now(timezone.utc).isoformat()


MARKETS = {'CN':'中国','GB':'英国','US':'美国'}
CURRENCIES = {'USD','CNY','GBP','EUR','JPY','CAD','AUD','CHF','HKD'}
CATEGORY_TERMS = {
    'Toys & Games':('玩具','toys'), 'Women Apparel':('女装','women clothing'),
    'Men':('男装','menswear'), 'Kids':('儿童用品','children products'),
    'Underwear & Sleepwear':('内衣睡衣','underwear sleepwear'),
    'Home Textile':('家用纺织品','home textiles'), 'Beauty & Health':('美妆个护','beauty personal care'),
    'Jewelry & Watches':('首饰','jewelry'), 'Home & Living':('家居用品','household goods'),
    'Cell Phones & Accessories':('手机配件','phone accessories'),
    'Apparel Accessories':('服饰配件','fashion accessories'), 'Pet Supplies':('宠物用品','pet supplies'),
}
TOPICS = {
    'regulations':('产品安全 标签 认证 规定','product safety labelling certification requirements'),
    'trend':('消费趋势 市场需求 行业报告','consumer trends market demand industry report'),
    'logistics':('跨境运输 进口 清关 规则','import shipping customs requirements'),
    'battery':('锂电池 货物 航空运输 托运人 UN38.3 包装','lithium battery air cargo shipper UN38.3 packaging regulations'),
    'ip':('商标 专利 检索 官方指南','trademark patent search official guidance'),
    'holidays':('法定节假日 放假安排','public holidays calendar'),
}
OFFICIAL = {
    'CN':'site:gov.cn OR site:samr.gov.cn OR site:customs.gov.cn OR site:cnipa.gov.cn',
    'US':'site:ftc.gov OR site:cpsc.gov OR site:fda.gov OR site:cbp.gov OR site:phmsa.dot.gov OR site:uspto.gov OR site:opm.gov',
    'GB':'site:gov.uk OR site:caa.co.uk',
}
OFFICIAL_DOMAINS = {
    'CN':('gov.cn',),
    'US':('ftc.gov','cpsc.gov','fda.gov','cbp.gov','phmsa.dot.gov','uspto.gov','opm.gov'),
    'GB':('gov.uk','caa.co.uk'),
}

RESEARCH_CHANNELS = {'search_interest':'搜索热度', 'social_trends':'社媒风格', 'retail_observe':'零售观察'}
SOCIAL_SOURCES = {
    'pinterest':('Pinterest','site:business.pinterest.com'),
    'tiktok':('TikTok','site:ads.tiktok.com'),
    'reddit':('Reddit','site:reddit.com'),
    'xiaohongshu':('小红书','site:xiaohongshu.com'),
}


def research_focus(session, focus):
    focus = str(focus or '').strip()
    if focus and (not re.fullmatch(r'[A-Za-z\u3400-\u9fff][A-Za-z\u3400-\u9fff\s/&-]{0,119}',focus)
                  or session.store.private_reason(focus)):
        raise ValueError('请输入公开品类、风格或场景关键词，例如：通勤妆容、户外露营。')
    return focus


def public_social_search(channel, query):
    """可选的公开索引读取；不安装渠道、不登录、不保存作者或分享身份。"""
    executable = shutil.which('agent-reach')
    if not executable:
        return None
    completed = subprocess.run([executable, channel, 'search', query, '--limit', '3',
        '--backend', 'public-web', '--timeout', '30'], capture_output=True, encoding='utf-8',
        timeout=40, env={**os.environ,'PYTHONIOENCODING':'utf-8'},
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        payload = json.loads(completed.stdout)
    except (ValueError,TypeError):
        raise ValueError('公开索引未返回有效结果') from None
    if not payload.get('ok'):
        code = (payload.get('error') or {}).get('code','UNAVAILABLE')
        raise ValueError('公开索引状态：'+str(code))
    results = []
    for item in payload.get('items',[]):
        url = urlsplit(item.get('url') or '')
        # 只接收公开帖子链接，去掉分享者标记及登录token。
        if channel=='xiaohongshu' and not (url.hostname in ('www.xiaohongshu.com','xiaohongshu.com') and url.path.startswith('/explore/')):
            continue
        if channel=='reddit' and not (url.hostname in ('www.reddit.com','reddit.com','old.reddit.com') and '/comments/' in url.path):
            continue
        title = str(item.get('title') or '')
        body = str(item.get('text') or '')
        if channel=='xiaohongshu':
            heading = title.removesuffix(' - 小红书').strip()
            if heading and heading in body:
                body = heading+'\n'+body.rsplit(heading,1)[-1]
            body = body.split('加载中')[0]
            author = str(item.get('author') or '').replace(' 关注','').strip()
            if author:
                body = body.replace(author,'')
        else:
            body = '\n'.join(line for line in body.splitlines() if not re.search(r'Posted by|^\*\*u/',line))
            body = re.sub(r'\bu/[A-Za-z0-9_-]+','[用户]',body)
        # 通用联系信息和平台页脚不进入快照或模型上下文。
        body = '\n'.join(line for line in body.splitlines() if not re.search(r'电话[:：]|地址[:：]|地址：|登录|^关注$',line))
        results.append({'title':title,'summary':body[:6500], 'url':url._replace(query='',fragment='').geturl(),
                        'date':item.get('published_at'), 'site_name':'Reddit' if channel=='reddit' else '小红书'})
    return results


class MarketTools:
    def __init__(self, public, settings):
        self.public = public
        self.settings = settings
        self.fx_policy = None

    def research(self, session, channel, *, market=None, focus='', platform='auto'):
        """独立检索公开搜索指标、社媒风格、零售栏目；不发送商品属性。"""
        market = market or session.state['market']
        if channel not in RESEARCH_CHANNELS or market not in MARKETS:
            raise ValueError('不支持的观察类型或市场')
        if platform not in ('auto', *SOCIAL_SOURCES):
            raise ValueError('不支持的社媒来源')
        focus = research_focus(session, focus)
        category = session.store.items[session.state['item_id']]['shop_main_cate']
        terms = CATEGORY_TERMS.get(category, (category, category))
        topic = focus or terms[1]
        country = {'CN':'China','GB':'United Kingdom','US':'United States'}[market]
        year = datetime.now(timezone(timedelta(hours=8))).year
        if channel == 'search_interest':
            searches = [
                ('公开搜索指数研究', f'{country} {topic} Google Trends search interest {year}'),
                ('Google 公开研究', f'{topic} search trends {year} site:thinkwithgoogle.com'),
            ]
        elif channel == 'social_trends':
            platforms = (['pinterest','tiktok','xiaohongshu' if market=='CN' else 'reddit']
                         if platform=='auto' else [platform])
            searches = []
            for name in platforms:
                label, domain = SOCIAL_SOURCES[name]
                words = (focus or terms[0])+' 风格 场景 趋势' if name=='xiaohongshu' else topic+' style trends'
                if name=='pinterest':
                    words = topic+' search increase Pinterest Predicts'
                searches.append((label, f'{words} {year} {domain}'))
        else:
            # 首次搜索开放发现零售商；第二次聚焦目标市场的零售分类与编辑栏目。
            retailers = {'GB':'site:boots.com OR site:johnlewis.com OR site:asos.com',
                         'US':'site:target.com OR site:sephora.com OR site:nordstrom.com',
                         'CN':'site:ikea.cn OR site:uniqlo.cn OR site:sephora.cn'}
            searches = [('零售品类与榜单', f'{country} {topic} official retailer shop categories collections'),
                        ('零售官网栏目', f'{topic} categories trends {retailers[market]}')]
        endpoint = 'https://api.deepseek.com/v1/tools/search'

        def fetch(spec):
            label, query = spec
            event = {'tool':channel, 'query':query, 'source':endpoint, 'source_group':label,
                     'market':market, 'focus':focus, 'fetched_at':now(), 'status':'failed',
                     'provider':'DeepSeek Search', 'cost_usd':None}
            try:
                if session.store.private_reason(query):
                    raise ValueError('查询包含受保护信息')
                social_channel = {'Reddit':'reddit','小红书':'xiaohongshu'}.get(label)
                if social_channel and shutil.which('agent-reach'):
                    event['provider'] = 'Agent Reach / public-web'
                    event['source'] = 'agent-reach '+social_channel+' search --backend public-web'
                    event['query'] = query.split(' site:')[0]
                    results = public_social_search(social_channel,event['query'])
                    event['status'] = 'received'
                    return event, results
                if self.settings.get('PROVIDER','deepseek')!='deepseek':
                    raise ValueError('当前服务商未配置 DeepSeek 搜索')
                if not self.settings.get('API_KEY'):
                    raise ValueError('搜索服务尚未配置')
                response = requests.post(endpoint, headers={'Authorization':'Bearer '+self.settings['API_KEY']},
                    json={'query':query,'count':5,'need_content':False}, timeout=(8,30), allow_redirects=False)
                event['http_status'] = response.status_code
                if response.status_code != 200:
                    raise ValueError(f'搜索服务返回 {response.status_code}')
                payload = response.json()
                event['usage'] = payload.get('usage')
                event['status'] = 'received'
                return event, payload.get('results', [])
            except (requests.RequestException, ValueError, TypeError, OSError, subprocess.TimeoutExpired) as error:
                event['error'] = type(error).__name__ if isinstance(error, requests.RequestException) else str(error)
                return event, []

        # 网络读取并行，证据编号与日志在主线程顺序写入。
        with ThreadPoolExecutor(max_workers=3) as pool:
            fetched = list(pool.map(fetch, searches))
        evidence, seen = [], set()
        for event, results in fetched:
            collected = []
            for result in results if isinstance(results,list) else []:
                if not isinstance(result,dict):
                    continue
                url = str(result.get('url') or '')
                try:
                    parts = urlsplit(url)
                except ValueError:
                    continue
                if parts.scheme not in ('http','https') or not parts.hostname or parts.username or parts.password:
                    continue
                canonical = (parts.hostname, parts.path.rstrip('/'))
                if canonical in seen:
                    continue
                # 零售只观察品类/榜单/编辑栏目，不留存单品详情页。
                if channel=='retail_observe' and re.search(r'/p/|/product[s]?/[^/]+|/dp/|/ip/|/[^/]*-\d{7,}(?:/|$)',parts.path,re.I):
                    continue
                if channel=='social_trends':
                    domains = {'Pinterest':'pinterest.com','TikTok':'tiktok.com','Reddit':'reddit.com','小红书':'xiaohongshu.com'}
                    domain = domains[event['source_group']]
                    if parts.hostname != domain and not parts.hostname.endswith('.'+domain):
                        continue
                summary = result.get('summary') or result.get('snippet') or ''
                if not isinstance(summary,str) or not summary.strip():
                    continue
                if channel=='retail_observe' and re.search(r'\bGMV\b|similarweb|店铺排名|销售额排名',summary+' '+parts.hostname,re.I):
                    continue
                summary = re.sub(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]+|(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\w)@[\w.-]+', '[联系信息省略]',summary)[:6500]
                # 搜索日期是发布标记；统计区间、地域以摘要正文为准。
                item = session.add_evidence(str(result.get('title') or event['source_group'])[:250],url,summary,
                    kind='external', purpose=channel, market_channel=channel, query=event['query'],
                    market=market, focus=focus or category, source_group=event['source_group'],
                    publisher=result.get('site_name') or parts.hostname,
                    information_time=result.get('date') or '发布日未注明；统计区间见摘录',
                    retrieval_method='search_summary', provider=event['provider'],
                    observation_scope='来源正文标注的地域与统计期间；market 仅为查询目标市场',
                    why_pre_listing='只检索公开品类、风格及使用场景，不含赛题商品编号或属性组合，不反查赛题单品结果。',
                    collection_note='公开搜索索引摘录；未登录来源网站，未保存作者身份；不作为完整帖子或完整评论。',
                    supports=RESEARCH_CHANNELS[channel])
                collected.append(item)
                seen.add(canonical)
                if len(collected)==2:
                    break
            event['evidence_ids'] = [e['id'] for e in collected]
            event['result_urls'] = [e['source'] for e in collected]
            if event['status']=='received':
                event['status'] = 'ok' if collected else 'empty'
            if not collected:
                message = ('查询未完成：'+event['error'] if event.get('error') else '本次公开检索未取得匹配资料。')
                collected.append(session.add_evidence(event['source_group'],endpoint,message,kind='gap',
                    purpose=channel,market_channel=channel,query=event['query'],market=market,
                    focus=focus or category,source_group=event['source_group'],supports=RESEARCH_CHANNELS[channel]))
            session.event('external_search',event)
            evidence.extend(collected)
        return evidence

    def web_search(self, session, purpose='regulations', *, market=None, focus=''):
        """AI 选择主题、市场和宏观关键词；受保护信息不进入查询。"""
        market = market or session.state['market']
        if market not in MARKETS or purpose not in TOPICS:
            raise ValueError('不支持的市场或搜索主题')
        chinese = market=='CN'
        category = session.store.items[session.state['item_id']]['shop_main_cate']
        category_words = CATEGORY_TERMS.get(category,('消费品','consumer products'))[0 if chinese else 1]
        topic = TOPICS[purpose][0 if chinese else 1]
        focus=str(focus or '').strip()
        # 允许品类与市场关键词，不接受编号、金额、网址或原始属性组合。
        if focus and re.fullmatch(r'[A-Za-z\u3400-\u9fff][A-Za-z\u3400-\u9fff\s/&-]{0,119}',focus) and not session.store.private_reason(focus):
            topic=focus
        country = MARKETS[market] if chinese else {'GB':'United Kingdom','US':'United States'}[market]
        query = f'{country} {category_words} {topic}'
        if purpose in ('holidays','trend'):
            query += ' '+str(datetime.now(timezone(timedelta(hours=8))).year)
        if purpose!='trend':
            query += ' '+OFFICIAL[market]
        if purpose=='battery':
            query=(f'锂电池 航空货运 托运人 包装 运输规定 site:caac.gov.cn -征求意见' if chinese
                   else f'{country} {topic} '+OFFICIAL[market]+' -passenger -baggage')
        # 查询由市场、公开品类和规划器的宏观关键词组成。
        reason = session.store.private_reason(query)
        if reason:
            return [session.add_evidence('市场查询', 'DeepSeek Search', '本次查询未发出。',kind='gap',purpose=purpose)]
        endpoint = 'https://api.deepseek.com/v1/tools/search'
        event = {'tool':'web_search','query':query,'source':endpoint,'market':market,'purpose':purpose,
                 'fetched_at':now(),'provider':'DeepSeek Search','status':'failed','cost_usd':None,
                 'cost_note':'搜索费用以服务账单为准，接口未返回单次费用。'}
        try:
            if self.settings.get('PROVIDER','deepseek')!='deepseek':
                raise ValueError('当前服务商未配置 DeepSeek 搜索')
            if not self.settings.get('API_KEY'):
                raise ValueError('搜索服务尚未配置')
            response = requests.post(endpoint,headers={'Authorization':'Bearer '+self.settings['API_KEY']},
                json={'query':query,'count':5,'need_content':False},timeout=(8,30),allow_redirects=False)
            event['http_status'] = response.status_code
            if response.status_code!=200:
                raise ValueError(f'搜索服务返回 {response.status_code}')
            payload = response.json()
            event['usage'] = payload.get('usage')
            results = payload.get('results',[])
            evidence=[]
            seen_urls=set()
            for result in results:
                if not isinstance(result,dict):
                    continue
                url = result.get('url','')
                parts = urlsplit(url)
                if parts.scheme not in ('http','https') or not parts.netloc or parts.username or parts.password:
                    continue
                canonical=parts._replace(fragment='').geturl()
                if canonical in seen_urls:
                    continue
                if purpose!='trend' and not any(parts.hostname==d or parts.hostname.endswith('.'+d) for d in OFFICIAL_DOMAINS[market]):
                    continue
                summary = result.get('summary') or result.get('snippet') or ''
                if not isinstance(summary,str) or not summary.strip():
                    continue
                title = str(result.get('title') or '公开市场资料')[:250]
                if purpose!='trend' and (re.search('征求意见|征求意見|draft|consultation',title+' '+summary,re.I) or '/YJZJ/' in parts.path):
                    continue
                if purpose=='battery' and (re.search(r'航空旅行|旅客|行李|passenger|baggage',title,re.I)
                        or not re.search(r'货物|货运|托运|空运|航空运输|航空運輸|UN\s?38|cargo|shipper|consignment',summary,re.I)):
                    continue
                summary = re.sub(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]+|(?<!\d)1[3-9]\d{9}(?!\d)','[联系信息省略]',summary)[:4500]
                info_time = result.get('date') or '来源未注明'
                item=session.add_evidence(title,url,summary,kind='external',query=query,purpose=purpose,
                    market=market,information_time=info_time,retrieval_method='search_summary',
                    provider='DeepSeek Search',publisher=result.get('site_name'),
                    why_pre_listing='公开品类、市场或通用规则信息，用于选品分析。',
                    collection_note='由搜索服务返回的来源摘要；未声称已抓取完整网页。',
                    supports={'regulations':'目标市场产品要求','trend':'品类需求与消费趋势','logistics':'进口与运输要求',
                              'battery':'带电商品运输要求','ip':'知识产权检索途径','holidays':'市场节假日安排'}[purpose])
                evidence.append(item)
                seen_urls.add(canonical)
                if len(evidence)==3:
                    break
            event['evidence_ids']=[e['id'] for e in evidence]
            event['result_urls']=[e['source'] for e in evidence]
            event['status']='ok' if evidence else 'empty'
            if evidence:
                return evidence
            return [session.add_evidence('市场查询结果',endpoint,'本次未找到匹配的公开资料。',kind='gap',query=query,purpose=purpose)]
        except (requests.RequestException,ValueError,TypeError) as error:
            message = type(error).__name__ if isinstance(error,requests.RequestException) else str(error)
            event['error']=message
            return [session.add_evidence('市场查询暂不可用',endpoint,'本次搜索未完成：'+message,kind='gap',query=query,purpose=purpose)]
        finally:
            session.event('external_search',event)

    def exchange_rates(self,session,base='USD'):
        base = str(base).upper()
        if base not in CURRENCIES:
            raise ValueError('请选择支持的币种')
        symbols=','.join(x for x in ('USD','CNY','GBP','EUR','JPY') if x!=base)
        endpoint='https://api.frankfurter.dev/v1/latest?'+urlencode({'base':base,'symbols':symbols})
        try:
            if self.fx_policy is None:
                response=requests.get('https://api.frankfurter.dev/robots.txt',timeout=15,allow_redirects=False)
                response.raise_for_status()
                policy=RobotFileParser()
                policy.parse(response.text.splitlines())
                self.fx_policy=(policy,response.text)
            policy,robots=self.fx_policy
            if not policy.can_fetch('O1ReviewDemo/1.0',endpoint):
                raise ValueError('来源不允许此次读取')
            response=requests.get(endpoint,timeout=20,allow_redirects=False)
            if response.status_code!=200:
                raise ValueError(f'汇率接口返回 {response.status_code}')
            data=response.json()
            lines=[f"参考汇率日期：{data['date']}。"]
            for currency,rate in data['rates'].items():
                lines.append(f"1 {base} = {rate} {currency}。")
            lines.append('银行参考汇率；实际结算采用收款渠道报价。')
            (session.directory/'exchange-policy.json').write_text(json.dumps({
                'robots':robots,'terms_source':'https://frankfurter.dev/',
                'terms':'官方文档提供公开免费 API，无需 API key；本工具使用 v1 参考汇率接口。','checked_at':now()},ensure_ascii=False),encoding='utf-8')
            return session.add_evidence('外汇参考汇率',endpoint,'\n'.join(lines),kind='external',query=f'{base} reference exchange rates',
                information_time=data['date'],purpose='exchange',retrieval_method='public_api',
                publisher='Frankfurter / European Central Bank',robots_checked=True,
                why_pre_listing='市场级参考汇率，用于跨境价格与结算分析。',supports='参考币种换算')
        except (requests.RequestException,ValueError,KeyError) as error:
            message=type(error).__name__ if isinstance(error,requests.RequestException) else str(error)
            return session.add_evidence('汇率查询暂不可用',endpoint,'本次汇率未取得：'+message,kind='gap',purpose='exchange')

    def holiday_calendar(self,session,*,market=None):
        market=market or session.state['market']
        if market!='GB':
            return self.web_search(session,'holidays',market=market)
        endpoint='https://www.gov.uk/bank-holidays.json'
        try:
            self.public.policy()
            if not self.public.robot.can_fetch('O1ReviewDemo/1.0',endpoint):
                raise ValueError('来源不允许此次读取')
            data=self.public.get(endpoint).json()
            start=datetime.now(timezone(timedelta(hours=8))).date()
            end=start+timedelta(days=90)
            regions={'england-and-wales':'英格兰与威尔士','scotland':'苏格兰','northern-ireland':'北爱尔兰'}
            lines=[f'查询期间：{start} 至 {end}。']
            found=0
            for region,label in regions.items():
                events=[e for e in data[region]['events'] if str(start)<=e['date']<=str(end)]
                lines.append(label+'：')
                for event in events:
                    found+=1
                    lines.append(f"{event['date']} {event['title']}"+(f"（{event['notes']}）" if event.get('notes') else ''))
            lines.append('银行假日可用于排期；具体揽收与派送日期由承运商公布。')
            if not found:
                raise ValueError('日历中没有查询期间的数据')
            (session.directory/'calendar-policy.json').write_text(json.dumps({'robots':self.public.robot_text,
                'terms':self.public.terms,'checked_at':now()},ensure_ascii=False),encoding='utf-8')
            return [session.add_evidence('英国未来90天节假日',endpoint,'\n'.join(lines),kind='external',
                query='United Kingdom bank holidays next 90 days',information_time=f'{start} 至 {end}',
                purpose='holidays',market=market,retrieval_method='public_api',publisher='GOV.UK',
                robots_checked=True,license='Open Government Licence',
                why_pre_listing='公开节假日日历，用于市场活动和履约排期。',supports='未来90天排期')]
        except (requests.RequestException,ValueError,KeyError) as error:
            message=type(error).__name__ if isinstance(error,requests.RequestException) else str(error)
            return [session.add_evidence('节假日查询暂不可用',endpoint,'本次日历未取得：'+message,kind='gap',purpose='holidays')]
