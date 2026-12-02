from collections.abc import Iterator

from openai import APIError, OpenAI

from ..ports import ModelUnavailable, TextGenerator, TextStreamer


class GatewayTextGenerator(TextGenerator, TextStreamer):
    """Único componente da aplicação que fala com o AI Gateway.

    Usa o endpoint compatível com OpenAI do gateway, com o nome lógico da
    capacidade no campo `model` e a chave do próprio gateway. O SDK não faz
    retry (`max_retries=0`): retry e fallback moram no gateway, senão as
    tentativas se multiplicam (com o padrão do SDK, 3 × 3 = 9 no provider).

    `max_output_tokens` é o limite de tokens de saída de cada chamada. A v1
    mandava 2000 nas chamadas Anthropic (F2, F3), onde o campo é obrigatório;
    o valor é decidido na composição, sem mudar a assinatura da porta.
    """

    def __init__(self, base_url: str, api_key: str, timeout: float, max_output_tokens: int):
        self._client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0, timeout=timeout)
        self._max_output_tokens = max_output_tokens

    def complete(self, capability: str, task: str, content: str) -> str:
        # Quando o gateway devolve erro, a cadeia dele (retry, fallback técnico e,
        # se a capacidade tiver, modelo fraco) já acabou: não há o que repetir aqui.
        try:
            response = self._client.chat.completions.create(
                model=capability,
                max_tokens=self._max_output_tokens,
                messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            )
        except APIError as error:  # status de erro, conexão recusada ou timeout
            raise ModelUnavailable(capability) from error
        return response.choices[0].message.content

    def stream(self, capability: str, task: str, content: str) -> Iterator[str]:
        # Consome o gateway também em streaming e repassa cada trecho assim que chega:
        # nada é acumulado aqui. O timeout do cliente vale para cada leitura (o tempo
        # sem receber nada), e não para a geração inteira.
        try:
            chunks = self._client.chat.completions.create(
                model=capability,
                max_tokens=self._max_output_tokens,
                messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
                stream=True,
            )
            for chunk in chunks:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except APIError as error:  # antes do 1º trecho ou no meio da geração
            raise ModelUnavailable(capability) from error
