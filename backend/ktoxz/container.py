"""Composition root: dựng mọi phụ thuộc một lần cho mỗi tiến trình (A7, A8).

API dựng `AppContainer` trong `create_app` và gắn vào `app.state`; worker dựng
`WorkerContainer` trong `main`. Không module nào khác tự tạo client hay kết nối.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from langchain_core.tools import BaseTool

from ktoxz.adapters.clock import SystemClock
from ktoxz.adapters.database import Database
from ktoxz.adapters.octop_harness import HarnessService, HarnessSettings
from ktoxz.adapters.ollama import OllamaProvider
from ktoxz.adapters.testgen_http import TestgenClient
from ktoxz.adapters.testgen_judge import JudgeClientSettings, TestgenJudgeClient
from ktoxz.config import Settings
from ktoxz.ports import ChatModel, JudgeGateway, TestgenGateway
from ktoxz.services.agent_tools import build_tools
from ktoxz.services.auth_service import LoginRateLimiter
from ktoxz.services.run_service import RunExecutor, RunSettings


@dataclass
class WorkerContainer:
    """Phụ thuộc của tiến trình judge worker."""

    settings: Settings
    database: Database
    judge: JudgeGateway

    async def aclose(self) -> None:
        await self.judge.aclose()
        await self.database.dispose()


@dataclass
class AppContainer:
    """Phụ thuộc của tiến trình API."""

    settings: Settings
    database: Database
    judge: JudgeGateway
    testgen: TestgenGateway
    chat_model: ChatModel
    harness: HarnessService
    executor: RunExecutor
    login_limiter: LoginRateLimiter
    agent_tools: list[BaseTool] = field(default_factory=list)

    async def aclose(self) -> None:
        await self.executor.shutdown()
        await self.harness.close()
        await self.chat_model.close()
        await self.testgen.aclose()
        await self.judge.aclose()
        await self.database.dispose()


def build_worker_container(settings: Settings) -> WorkerContainer:
    return WorkerContainer(
        settings=settings,
        database=Database(settings.database_url),
        judge=TestgenJudgeClient(
            settings.testgen_api_url,
            settings.testgen_api_key,
            config=JudgeClientSettings.from_settings(settings),
        ),
    )


def build_app_container(settings: Settings) -> AppContainer:
    database = Database(settings.database_url)
    testgen = TestgenClient(settings.testgen_api_url, settings.testgen_api_key)
    chat_model = OllamaProvider(settings.ollama_base_url, settings.chat_model)
    tools = build_tools(database, testgen, settings.max_tool_output_chars)
    harness = HarnessService(
        HarnessSettings(
            ollama_base_url=settings.ollama_base_url,
            chat_model=settings.chat_model,
            workspace=settings.harness_workspace,
        ),
        tools,
    )
    executor = RunExecutor(database, harness, chat_model, RunSettings.from_settings(settings))
    return AppContainer(
        settings=settings,
        database=database,
        judge=TestgenJudgeClient(
            settings.testgen_api_url,
            settings.testgen_api_key,
            config=JudgeClientSettings.from_settings(settings),
        ),
        testgen=testgen,
        chat_model=chat_model,
        harness=harness,
        executor=executor,
        login_limiter=LoginRateLimiter(SystemClock()),
        agent_tools=tools,
    )
