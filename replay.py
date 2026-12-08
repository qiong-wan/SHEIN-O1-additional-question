"""只读验证并回放已保存会话；无网络、无模型调用。"""
import argparse
from server import App, encoded

parser=argparse.ArgumentParser()
parser.add_argument('session_id')
args=parser.parse_args()
app=App()
s=app.session(args.session_id)
result=app.verify(s)
print(encoded(result))
if not result['ok']:
    raise SystemExit(1)
for message in s.state['messages']:
    print('\n'+message['role']+': '+message['content'])
    for claim in message.get('claims',[]):
        print('  '+claim['type']+': '+claim['text']+' '+str(claim.get('citations',[])))
