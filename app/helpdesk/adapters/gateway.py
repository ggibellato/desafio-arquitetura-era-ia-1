from openai import OpenAI

from ..ports import TextGenerator


class GatewayTextGenerator(TextGenerator):
    """Único componente da aplicação que fala com o AI Gateway.

    Usa o endpoint compatível com OpenAI do gateway, com o nome lógico da
    capacidade no campo `model` e a chave do próprio gateway. O SDK não faz
    retry (`max_retries=0`): retry e fallback moram no gateway, senão as
    tentativas se multiplicam (com o padrão do SDK, 3 × 3 = 9 no provider).
    """

    def __init__(self, base_url: str, api_key: str, timeout: float):
        self._client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0, timeout=timeout)

    def complete(self, capability: str, task: str, content: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
        )
        return response.choices[0].message.content
