import json
import os
from pathlib import Path
import subprocess
import pytest


def test_native_rdp_component_and_retry_policy(tmp_path):
    if os.name!='nt':pytest.skip('Windows RDP ActiveX required')
    compiler=Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    if not compiler.is_file():pytest.skip('.NET Framework compiler unavailable')
    root=Path(__file__).parents[1]
    common=[str(compiler),'/nologo','/platform:x64','/codepage:65001','/reference:System.Windows.Forms.dll',
            '/reference:System.Drawing.dll','/reference:System.Web.Extensions.dll','/reference:Microsoft.CSharp.dll']
    policy=tmp_path/'policy.exe'
    compiled=subprocess.run(common+['/target:exe','/main:SessionPolicyTests','/out:'+str(policy),str(root/'native/SessionKeeper.cs'),str(root/'tests/SessionPolicyTests.cs')],capture_output=True,timeout=30)
    assert compiled.returncode==0,compiled.stdout.decode('utf-8','replace')+compiled.stderr.decode('utf-8','replace')
    result=subprocess.run([str(policy)],check=True,capture_output=True,text=True,timeout=15)
    assert 'PASS:' in result.stdout
    helper=tmp_path/'WindowsComputerSession.exe'
    subprocess.run(common+['/target:winexe','/out:'+str(helper),str(root/'native/SessionKeeper.cs')],check=True,capture_output=True,timeout=30)
    sid='a'*32
    profile=tmp_path/(sid+'.json')
    profile.write_text(json.dumps({'id':sid,'name':'component test','host':'192.0.2.1','port':3389,'credential_target':'WindowsComputerMCP/RDP/'+sid}))
    # Self-test never reads a credential or calls RDP Connect(). It creates an
    # off-screen ActiveX host, subscribes to events and validates its properties.
    result=subprocess.run([str(helper),'--self-test',str(profile)],capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
    state=json.loads(profile.with_suffix('.status').read_text('utf-8'))
    assert result.returncode==0,state
    assert state['state']=='SELF_TEST_OK',state
