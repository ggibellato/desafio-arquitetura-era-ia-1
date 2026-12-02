import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from ..ports import ModelUnavailable, TaskRunner, Work


class InMemoryTaskRunner(TaskRunner):
    """Estado das tarefas em memória, no processo da aplicação (ADR 0011).

    Cada trabalho roda numa thread do executor, fora da requisição que o pediu.
    O estado se perde se a aplicação reiniciar: sobreviver a reinício com
    tarefas em andamento está fora de escopo (EXERCICIO.md:299). Exige um único
    processo da aplicação, porque cada processo teria o seu próprio registro.
    """

    def __init__(self, max_tasks: int):
        self._executor = ThreadPoolExecutor(max_workers=max_tasks, thread_name_prefix="task")
        self._tasks: dict[str, dict] = {}
        self._lock = threading.Lock()

    def submit(self, work: Work) -> str:
        task_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._tasks[task_id] = {"state": "pending", "done": 0, "total": None}
        self._executor.submit(self._run, task_id, work)
        return task_id

    def get(self, task_id: str) -> dict | None:
        with self._lock:
            task = self._tasks.get(task_id)
            return dict(task) if task else None

    def _update(self, task_id: str, **fields) -> None:
        with self._lock:
            self._tasks[task_id].update(fields)

    def _run(self, task_id: str, work: Work) -> None:
        self._update(task_id, state="running")
        try:
            result = work(lambda done, total: self._update(task_id, done=done, total=total))
        except ModelUnavailable:
            self._update(task_id, state="failed",
                         reason="Nenhum modelo de IA disponível para gerar o relatório. Peça de novo em instantes.")
        except Exception as error:  # qualquer falha termina a tarefa: ela nunca fica presa em "running"
            self._update(task_id, state="failed", reason=f"Falha ao gerar o relatório: {type(error).__name__}")
        else:
            self._update(task_id, state="done", result=result)
