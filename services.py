"""Fixed-host HTTPS API adapters, without redirects, request logging or retries."""
import base64,ctypes as C,http.client,json,os,ssl
import translation_monitor as monitor
from urllib.parse import urlsplit,quote
ENDPOINTS={'DeepSeek':'https://api.deepseek.com','OpenAI':'https://api.openai.com/v1','Gemini':'https://generativelanguage.googleapis.com/v1beta','Claude':'https://api.anthropic.com','Qwen':'https://dashscope.aliyuncs.com/compatible-mode/v1','Kimi':'https://api.moonshot.cn/v1','GLM':'https://open.bigmodel.cn/api/paas/v4','Doubao':'https://ark.cn-beijing.volces.com/api/v3'}
class Blob(C.Structure):
 _fields_=[('size',C.c_uint32),('data',C.c_void_p)]
def _crypt(raw,encrypt):
 buf=C.create_string_buffer(raw);src=Blob(len(raw),C.cast(buf,C.c_void_p));out=Blob();dll=C.WinDLL('crypt32',use_last_error=True);fn=dll.CryptProtectData if encrypt else dll.CryptUnprotectData
 if not fn(C.byref(src),None,None,None,None,1,C.byref(out)):raise ValueError('Windows 无法处理保存的密钥，请重新输入。')
 try:return C.string_at(out.data,out.size)
 finally:
  C.memset(out.data,0,out.size);C.windll.kernel32.LocalFree(C.c_void_p(out.data))
def protect(s):return base64.b64encode(_crypt(s.encode(),True)).decode('ascii')
def unprotect(s):return _crypt(base64.b64decode(s,validate=True),False).decode()
def _post(url,headers,body):
 if os.environ.get('LEXIDESK_TEST_MODE')=='1':raise RuntimeError('隔离测试禁止外部连接。')
 u=urlsplit(url)
 if u.scheme!='https' or u.netloc not in {urlsplit(x).netloc for x in ENDPOINTS.values()}:raise ValueError('非预设服务地址')
 c=http.client.HTTPSConnection(u.hostname,timeout=90,context=ssl.create_default_context());h={'Content-Type':'application/json; charset=utf-8',**headers}
 try:
  payload=json.dumps(body,ensure_ascii=False).encode()
  ticket=monitor.sending()
  c.request('POST',u.path,payload,h);r=c.getresponse()
  if not 200<=r.status<300:raise RuntimeError(f'服务返回 HTTP {r.status}。请检查模型 ID、密钥权限、余额或区域。未自动重试。')
  data=r.read(4*1024*1024+1)
  if len(data)>4*1024*1024:raise ValueError('服务响应过大')
  parsed=json.loads(data)
  monitor.returned(ticket,parsed)
  return parsed
 except (OSError,http.client.HTTPException):raise RuntimeError('网络、证书或超时错误；未自动重试。') from None
 finally:c.close()
def client(provider,model,key):
 if provider not in ENDPOINTS or not model.strip() or not key:raise ValueError('请在 API 设置中填写模型 ID 和密钥。')
 base=ENDPOINTS[provider];model=model.strip()
 def ask(prompt):
  if provider=='Gemini':
   url=base+'/models/'+quote(model.removeprefix('models/'),safe='')+':generateContent';h={'x-goog-api-key':key};body={'contents':[{'parts':[{'text':prompt}]}],'generationConfig':{'responseMimeType':'application/json'}}
  elif provider=='Claude':url=base+'/v1/messages';h={'x-api-key':key,'anthropic-version':'2023-06-01'};body={'model':model,'max_tokens':4096,'messages':[{'role':'user','content':prompt}]}
  else:url=base+'/chat/completions';h={'Authorization':'Bearer '+key};body={'model':model,'messages':[{'role':'user','content':prompt}]}
  data=_post(url,h,body)
  try:
   if provider=='Gemini':text=''.join(v.get('text','') for v in data['candidates'][0]['content']['parts'] if not v.get('thought'))
   elif provider=='Claude':text=''.join(v['text'] for v in data['content'] if v['type']=='text')
   else:text=data['choices'][0]['message']['content']
   text=text.strip();text=text.split('\n',1)[1].rsplit('```',1)[0] if text.startswith('```') and text.endswith('```') else text
   result=json.loads(text)
   if not isinstance(result,dict):raise ValueError()
   return result
  except (ValueError,IndexError,KeyError,TypeError,AttributeError):raise ValueError('模型未返回所需 JSON 格式；未自动重试。') from None
 return ask
