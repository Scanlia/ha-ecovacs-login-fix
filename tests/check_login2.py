import homeassistant  # first: sets up the httpx alias
import asyncio,os,shutil,tempfile
import base64,json,re
from unittest.mock import AsyncMock,patch
from urllib.parse import urlparse
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding,rsa
KEY=rsa.generate_private_key(public_exponent=65537,key_size=2048)
PUB=base64.b64encode(KEY.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
dec=lambda v:KEY.decrypt(base64.b64decode(v),padding.PKCS1v15()).decode()
PW="s3cret-Pass?word"; MAIL="someone@example.com"
class R:
    status=200; headers={"Content-Type":"text/plain"}
    def __init__(s,d): s.d=d
    def raise_for_status(s): pass
    async def json(s,**k): return s.d
    async def __aenter__(s): return s
    async def __aexit__(s,*a): pass
class Fake:
    def __init__(s): s.calls=[]; s.trusted=False
    def get(s,url,params=None,timeout=None):
        ep=urlparse(url).path; host=urlparse(url).hostname; s.calls.append((host,ep,params)); ok=lambda d:R({"code":"0000","data":d})
        if ep.endswith("getConfig"): return ok([{"key":params["keys"],"value":json.dumps({"publicKey":PUB})}])
        if ep.endswith("user/login2"):
            assert "/v2/" in ep
            if dec(params["encryptPwd"])!=PW or dec(params["encryptAccount"])!=MAIL: return R({"code":"10102","msg":"Incorrect password."})
            return ok({"loginResult":"SUCCESS","uid":"u1","accessToken":"a1"} if s.trusted else {"loginResult":"HIGH_RISK","loginRiskScene":"NEW_DEVICE","riskTicket":"T1"})
        if ep.endswith("sendEmailVerifyCode"): return ok({"verifyId":"V1"}) if params["verifyType"]=="EMAIL_LOGIN_RISK_CHECK" else R({"code":"0003","msg":"Parameter error"})
        if ep.endswith("loginByRiskVerify"):
            assert (params["riskTicket"],params["verifyId"])==("T1","V1")
            if params["verifyCode"]!="123456": return R({"code":"1012","msg":"bad code"})
            s.trusted=True; return ok({"uid":"u1","accessToken":"a1"})
        if ep.endswith("user/login"): return R({"code":"1013","msg":"Please update to the latest version to continue."})
        if "uthcode" in ep.lower() or "authCode" in ep: return ok({"authCode":"C1"})
        raise AssertionError(url)
    def post(s,url,json=None,params=None,headers=None,timeout=None):
        s.calls.append((urlparse(url).hostname,urlparse(url).path,json)); return R({"result":"ok","userId":"u1","token":"TK","last":604800000})

from homeassistant import auth,bootstrap,config_entries,loader
from homeassistant.core import HomeAssistant,CoreState
F=lambda h:h.config_entries.flow
async def start(hass,pw=PW):
    r=await F(hass).async_init("ecovacs",context={"source":"user"})
    r=await F(hass).async_configure(r["flow_id"],{"mode":"cloud"}); assert r["step_id"]=="auth"
    return await F(hass).async_configure(r["flow_id"],{"username":MAIL,"password":pw,"country":"AU"})
async def main():
    d=tempfile.mkdtemp(); shutil.copytree("custom_components",d+"/custom_components")
    hass=HomeAssistant(d); hass.config.skip_pip=True; loader.async_setup(hass)
    hass.config_entries=config_entries.ConfigEntries(hass,{}); await bootstrap.async_load_base_functionality(hass)
    hass.auth=await auth.auth_manager_from_config(hass,[],[]); hass.set_state(CoreState.running)
    i=await loader.async_get_integration(hass,"ecovacs"); print("loaded",i.name,i.version,"custom:",not i.is_built_in)
    assert not i.is_built_in
    import custom_components.ecovacs.config_flow as cf, custom_components.ecovacs as ce, custom_components.ecovacs.controller as ct
    assert cf.__file__.startswith(d)
    fake=Fake()
    with patch("homeassistant.helpers.aiohttp_client.async_get_clientsession",return_value=fake),patch.object(cf.MqttClient,"verify_config",AsyncMock()),patch.object(ce,"async_setup_entry",AsyncMock(return_value=True)):
        r=await start(hass,"nope"); assert r["errors"]=={"base":"invalid_auth"},r; print("PASS wrong password -> clear message")
        r=await start(hass); assert (r["type"],r["step_id"])==("form","device_verification"),r; print("PASS new device -> asks for emailed code")
        r=await F(hass).async_configure(r["flow_id"],{"verification_code":"000000"}); assert r["errors"]=={"base":"invalid_verification_code"},r; print("PASS wrong code -> clear message")
        r=await F(hass).async_configure(r["flow_id"],{"verification_code":" 123456 "}); assert r["type"]=="create_entry",r; print("PASS right code -> added; saved keys",sorted(r["data"]))
        await hass.async_block_till_done()
        e=hass.config_entries.async_entries("ecovacs")[0]
        for label,drop in(("restart, saved session",False),("restart, password login",True)):
            if drop: hass.config_entries.async_update_entry(e,data={k:v for k,v in e.data.items() if "account_cred" not in k})
            n=len(fake.calls); c=ct.EcovacsController(hass,e); cr=await c._authenticator.authenticate(); assert cr.token=="TK"
            new=[x[1].rsplit("/",1)[-1] for x in fake.calls[n:]]; assert not [x for x in new if "sendEmail" in x]; print("PASS",label,"-> no new code",new); await c._authenticator.teardown()
    hosts={h for h,_,_ in fake.calls}; assert all(h.endswith((".ecovacs.com",".ecouser.net")) for h in hosts),hosts; assert PW not in repr(fake.calls); print("PASS only Ecovacs hosts, password never sent in the clear",hosts)
    await hass.async_stop(force=True)
asyncio.run(main())
