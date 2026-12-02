from types import SimpleNamespace

from normativa_cmf import embeddings


def test_contar_tokens_cuenta_los_ids_de_cada_texto(monkeypatch):
    def tokenizer(textos):
        return {"input_ids": [[0, *range(len(t.split())), 2] for t in textos]}

    monkeypatch.setattr(embeddings, "_modelo", lambda: SimpleNamespace(tokenizer=tokenizer))
    assert embeddings.contar_tokens(["uno dos", "tres"]) == [4, 3]
