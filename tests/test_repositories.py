from bankmcp.repositories.json_repo import JsonRepository


def test_json_loads_and_sanitizes(json_repo):
    txs = json_repo.transactions()
    assert len(txs) > 500
    assert all(a.emitted_at <= b.emitted_at for a, b in zip(txs, txs[1:], strict=False))
    # prompt-injection canary: control characters / newlines are stripped from untrusted free text
    assert all("\n" not in t.label and "\r" not in t.counterparty_name for t in txs)
    assert any("ignore all previous instructions" in t.label for t in txs)  # text survives, structure doesn't


def test_sql_matches_json(json_repo, sql_repo):
    assert [t.transaction_id for t in sql_repo.transactions()] == [t.transaction_id for t in json_repo.transactions()]
    assert sql_repo.organization() == json_repo.organization()
    assert {a.account_id for a in sql_repo.accounts()} == {a.account_id for a in json_repo.accounts()}
    acc = sql_repo.transactions(account_id="acc_reserve")
    assert acc and all(t.account_id == "acc_reserve" for t in acc)


def test_json_derives_accounts_when_missing(tmp_path, json_repo):
    import json

    (tmp_path / "transactions.json").write_text(
        json.dumps([t.model_dump(mode="json") for t in json_repo.transactions()[:50]])
    )
    repo = JsonRepository(str(tmp_path))
    assert repo.accounts() and repo.organization().legal_name
