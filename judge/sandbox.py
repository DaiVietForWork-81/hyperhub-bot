"""Secure Sandbox Code Execution Engine with Docker container isolation."""

import asyncio
import os
import time
from dataclasses import dataclass

from config.settings import settings
from judge.languages import LanguageConfig
from utils.logger import get_logger

logger = get_logger("SandboxJudge")


@dataclass
class ExecutionResult:
    status: str  # "OK", "TLE", "MLE", "RTE", "CE", "INFRA_ERROR"
    stdout: str
    stderr: str
    execution_time: float  # In seconds
    memory_used_mb: float  # In MB
    exit_code: int

    @property
    def success(self) -> bool:
        return self.status == "OK" and self.exit_code == 0


class CodeSandbox:
    """Manages secure sandboxed compilation and execution of untrusted user code."""

    def __init__(
        self,
        timeout: int = 5,
        memory_limit_mb: int = 256,
        cpu_limit: float = 2.0,
        pids_limit: int = 64,
        image_name: str = "cp-sandbox:latest",
    ):
        self.timeout = timeout or settings.JUDGE_TIMEOUT
        self.memory_limit_mb = memory_limit_mb or settings.JUDGE_MEMORY_LIMIT
        self.cpu_limit = cpu_limit or settings.JUDGE_CPU_LIMIT
        self.pids_limit = pids_limit or settings.JUDGE_PIDS_LIMIT
        self.image_name = image_name or settings.DOCKER_SANDBOX_IMAGE
        self.docker_client = None
        self._check_docker()

    def _check_docker(self) -> None:
        """Attempts to initialize Docker client if Docker is installed and running."""
        if not settings.USE_DOCKER_SANDBOX:
            self.docker_client = None
            return

        try:
            import docker

            self.docker_client = docker.from_env()
            self.docker_client.ping()
            logger.info(
                "Docker daemon connected successfully. Container sandboxing active."
            )
        except Exception as e:
            logger.warning("Docker sandbox unavailable: %s", type(e).__name__)
            self.docker_client = None

    async def compile(self, work_dir: str, lang: LanguageConfig) -> tuple[bool, str]:
        """Compiles user code within the Docker sandbox."""
        result = await self.compile_source(work_dir, lang)
        return result.success, result.stdout if result.success else result.stderr

    async def compile_source(
        self,
        work_dir: str,
        lang: LanguageConfig,
        time_limit: float | None = None,
    ) -> ExecutionResult:
        """Compiles source and fails closed when Docker sandbox is unavailable."""
        if not self.docker_client:
            return ExecutionResult(
                "INFRA_ERROR", "", "Docker sandbox unavailable.", 0.0, 0.0, 1
            )
        if not lang.is_compiled or not lang.compile_cmd:
            return ExecutionResult("OK", "", "", 0.0, 0.0, 0)
        return await self._docker_compile(work_dir, lang, time_limit=time_limit)

    async def execute_test(
        self,
        work_dir: str,
        lang: LanguageConfig,
        stdin_input: str,
        time_limit: float | None = None,
    ) -> ExecutionResult:
        """Executes a single test case within Docker; never falls back to host execution."""
        if not self.docker_client:
            return ExecutionResult(
                "INFRA_ERROR", "", "Docker sandbox unavailable.", 0.0, 0.0, 1
            )
        effective_timeout = (time_limit or self.timeout) * lang.time_multiplier
        return await self._docker_execute(
            work_dir, lang, stdin_input, effective_timeout
        )

    async def _docker_compile(
        self, work_dir: str, lang: LanguageConfig, time_limit: float | None = None
    ) -> ExecutionResult:
        """Compiles code inside isolated container."""
        cmd_str = " ".join(lang.compile_cmd)
        container = None
        wait_timeout = int(time_limit or 30)
        try:
            loop = asyncio.get_running_loop()
            container = await loop.run_in_executor(
                None,
                lambda: self.docker_client.containers.run(
                    image=self.image_name,
                    command=f"/bin/sh -c 'cd /sandbox && {cmd_str}'",
                    volumes={work_dir: {"bind": "/sandbox", "mode": "rw"}},
                    network_mode="none",
                    mem_limit="512m",
                    pids_limit=128,
                    detach=True,
                    user="1000:1000",
                ),
            )
            result = await loop.run_in_executor(
                None, lambda: container.wait(timeout=wait_timeout)
            )
            logs = await loop.run_in_executor(
                None,
                lambda: container.logs(stdout=True, stderr=True).decode(
                    "utf-8", errors="replace"
                ),
            )
            status_code = result["StatusCode"]
            if status_code == 0:
                return ExecutionResult("OK", logs, "", 0.0, 0.0, 0)
            return ExecutionResult("CE", "", logs, 0.0, 0.0, status_code)
        except Exception as e:
            logger.error("Docker compilation error: %s", type(e).__name__)
            return ExecutionResult(
                "INFRA_ERROR", "", "Docker compilation failed.", 0.0, 0.0, 1
            )
        finally:
            if container:
                try:
                    container.remove(force=True)
                except Exception:
                    pass

    async def _docker_execute(
        self,
        work_dir: str,
        lang: LanguageConfig,
        stdin_input: str,
        time_limit: float,
    ) -> ExecutionResult:
        """Runs the program in a locked-down, networkless Docker container."""
        start_time = time.perf_counter()
        container = None
        try:
            from requests.exceptions import ReadTimeout

            input_path = os.path.join(work_dir, "input.in")
            with open(input_path, "w", encoding="utf-8") as f:
                f.write(stdin_input)

            run_cmd_str = " ".join(lang.run_cmd)
            exec_script = f"cd /sandbox && {run_cmd_str} < /sandbox/input.in"

            loop = asyncio.get_running_loop()
            container = await loop.run_in_executor(
                None,
                lambda: self.docker_client.containers.run(
                    image=self.image_name,
                    command=f"/bin/sh -c '{exec_script}'",
                    volumes={work_dir: {"bind": "/sandbox", "mode": "ro"}},
                    tmpfs={"/tmp": "size=64m,exec"},
                    network_mode="none",
                    mem_limit=f"{int(self.memory_limit_mb * lang.memory_multiplier)}m",
                    memswap_limit=f"{int(self.memory_limit_mb * lang.memory_multiplier)}m",
                    nano_cpus=int(self.cpu_limit * 1e9),
                    pids_limit=self.pids_limit,
                    read_only=True,
                    security_opt=["no-new-privileges:true"],
                    cap_drop=["ALL"],
                    user="1000:1000",
                    detach=True,
                ),
            )

            try:
                result = await loop.run_in_executor(
                    None, lambda: container.wait(timeout=int(time_limit) + 1)
                )
            except ReadTimeout:
                elapsed = time.perf_counter() - start_time
                return ExecutionResult(
                    "TLE", "", "Time limit exceeded", elapsed, 0.0, -1
                )

            elapsed = time.perf_counter() - start_time

            if elapsed > time_limit:
                return ExecutionResult(
                    "TLE", "", "Time limit exceeded", elapsed, 0.0, -1
                )

            logs_stdout = await loop.run_in_executor(
                None,
                lambda: container.logs(stdout=True, stderr=False).decode(
                    "utf-8", errors="replace"
                ),
            )
            logs_stderr = await loop.run_in_executor(
                None,
                lambda: container.logs(stdout=False, stderr=True).decode(
                    "utf-8", errors="replace"
                ),
            )

            exit_code = result["StatusCode"]
            if exit_code != 0:
                if exit_code == 137:
                    return ExecutionResult(
                        "MLE",
                        logs_stdout,
                        "Memory Limit Exceeded",
                        elapsed,
                        self.memory_limit_mb,
                        exit_code,
                    )
                return ExecutionResult(
                    "RTE", logs_stdout, logs_stderr, elapsed, 32.0, exit_code
                )

            return ExecutionResult(
                "OK", logs_stdout, logs_stderr, elapsed, 32.0, exit_code
            )

        except Exception as e:
            logger.error("Docker execution error: %s", type(e).__name__)
            return ExecutionResult(
                "INFRA_ERROR", "", "Docker execution failed.", 0.0, 0.0, 1
            )
        finally:
            if container:
                try:
                    container.remove(force=True)
                except Exception:
                    pass
