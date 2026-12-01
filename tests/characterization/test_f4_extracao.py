"""F4 Extrair dados do pedido: POST /tickets/extraction."""

import pytest

from conftest import TICKET_ENUNCIADO, assert_json

ROTA = "/tickets/extraction"


@pytest.mark.parametrize(
    ("ticket", "order_number", "product"),
    [
        (TICKET_ENUNCIADO, "#481516", None),
        # Nota fiscal de 6 dígitos antes do pedido: a v1 devolve o número do pedido.
        ({"ticket_id": "TK-00002",
          "text": "Tenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, pedido #605065."},
         "#605065", None),
        # Ticket sem pedido.
        ({"ticket_id": "TK-00265", "text": "Vocês têm loja física na minha cidade? Moro em Campinas"},
         None, None),
    ],
)
def test_extrai_os_dados_do_pedido(api, ticket, order_number, product):
    resposta = api.post(ROTA, json=ticket)
    assert_json(resposta, 200, {"ticket_id": ticket["ticket_id"], "order_number": order_number, "product": product})


def test_erro_sem_ticket_id(api):
    resposta = api.post(ROTA, json={"text": "pedido #123456"})
    assert_json(resposta, 422, {"detail": [{
        "type": "missing", "loc": ["body", "ticket_id"], "msg": "Field required",
        "input": {"text": "pedido #123456"},
    }]})
