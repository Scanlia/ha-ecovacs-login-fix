import base64,json,re
from unittest.mock import AsyncMock,patch
from urllib.parse import urlparse
import pytest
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
@pytest.fixture(autouse=True)
def _c(enable_custom_integrations): yield
@pytest.fixture
def fake():
    f=Fake()
    with patch("homeassistant.helpers.aiohttp_client.async_get_clientsession",return_value=f),patch("custom_components.ecovacs.config_flow.MqttClient.verify_config",AsyncMock()),patch("custom_components.ecovacs.async_setup_entry",AsyncMock(return_value=True)): yield f
async def start(hass,pw=PW):
    r=await hass.config_entries.flow.async_init("ecovacs",context={"source":"user"})
    r=await hass.config_entries.flow.async_configure(r["flow_id"],{"mode":"cloud"}); assert r["step_id"]=="auth"
    return await hass.config_entries.flow.async_configure(r["flow_id"],{"username":MAIL,"password":pw,"country":"AU"})
async def test_new_device(hass,fake):
    r=await start(hass); assert (r["type"],r["step_id"])==("form","device_verification"),r
    r=await hass.config_entries.flow.async_configure(r["flow_id"],{"verification_code":"000000"}); assert r["errors"]=={"base":"invalid_verification_code"}
    r=await hass.config_entries.flow.async_configure(r["flow_id"],{"verification_code":" 123456 "}); assert r["type"]=="create_entry",r
    # what a restart does: the saved entry logs in again with the same device id, without a code
    from custom_components.ecovacs.controller import EcovacsController
    n=len(fake.calls); c=EcovacsController(hass,r["data"]); cr=await c._authenticator.authenticate(); assert cr.token=="TK"
    assert not [x for x in fake.calls[n:] if "sendEmail" in x[1]]; await c._authenticator.teardown()
    hosts={h for h,_,_ in fake.calls}; print("hosts",hosts); assert all(h.endswith(("ecovacs.com","ecouser.net")) for h in hosts)
    assert PW not in repr(fake.calls)
async def test_wrong_password(hass,fake):
    r=await start(hass,"nope"); assert r["errors"]=={"base":"invalid_auth"}
