"""Qpilot is public branding; legacy contracts and secret guards still work."""
import pytest

from backend.android_interact import flow_secrets, generated_secrets
from backend.qa_contracts import parse_contract
from backend.qa_oracles import resolve_private_inputs
from backend.safety import clean_env, redact


@pytest.mark.parametrize('prefix', ['QPILOT','BLOWAI'])
def test_both_contract_reference_families_resolve_private_aliases(prefix):
    other = 'BLOWAI' if prefix == 'QPILOT' else 'QPILOT'
    ref = prefix+'_SECRET_PASSWORD'
    db = prefix+'_DB_TEST'
    raw = {'test_environment':True,'flows':[{'id':'login','title':'Login','approved':True,
        'steps':[{'action':'fill','locator':{'strategy':'css','value':'#password'},'secret_ref':ref},
                 {'action':'assert_visible','locator':{'strategy':'css','value':'#account'}}]}],
        'checks':[{'id':'stored','title':'Stored status','kind':'sqlite','database_ref':db,
                   'query':'SELECT status FROM account','expected':'active'}]}
    inputs = resolve_private_inputs(parse_contract(raw),{other+'_SECRET_PASSWORD':'private-value',other+'_DB_TEST':'private.sqlite'})
    assert inputs['secrets'][ref] == 'private-value' and inputs['databases'][db] == 'private.sqlite'


def test_both_names_are_redacted_and_stripped_from_untrusted_worker_environments(monkeypatch):
    env = {'QPILOT_SECRET_ACCOUNT':'new-private','BLOWAI_SECRET_ACCOUNT':'old-private',
           'QPILOT_DB_TEST':'new.sqlite','BLOWAI_DB_TEST':'old.sqlite','PATH':'safe-path'}
    for key,value in env.items():
        if '_SECRET_' in key:
            monkeypatch.setenv(key,value)
    assert clean_env(env) == {'PATH':'safe-path'}
    assert 'new-private' not in redact('new-private old-private')
    assert 'old-private' not in redact('new-private old-private')


def test_new_auto_flows_use_qpilot_and_old_saved_values_remain_available():
    assert all(key.startswith('QPILOT_SECRET_') for key in generated_secrets())
    values = flow_secrets({'BLOWAI_SECRET_TEST_PASSWORD':'private-password'},
                         {'BLOWAI_SECRET_AUTO_ACCOUNT_USERNAME':'saved-user'})
    assert values['QPILOT_SECRET_TEST_PASSWORD'] == 'private-password'
    assert values['QPILOT_SECRET_AUTO_ACCOUNT_USERNAME'] == values['BLOWAI_SECRET_AUTO_ACCOUNT_USERNAME'] == 'saved-user'
