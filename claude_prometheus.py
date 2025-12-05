import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import daemon_metrics
import requests
from prometheus_client import Counter, Gauge, Info, start_http_server
from the_conf import TheConf

conf = TheConf(
    {
        "source_order": ["env", "files"],
        "config_files": [
            "/etc/claude-prometheus/claude-prometheus.json",
            "~/.config/claude-prometheus.json",
        ],
        "parameters": [
            {"name": {"default": "claude-prometheus"}},
            {"apikey": {"type": str}},
            {
                "loop": [
                    {"interval": {"default": 30, "help": "seconds"}},
                    {
                        "lookback": {
                            "default": 60,
                            "help": "in minutes, how far back to look for usage",
                        }
                    },
                ]
            },
            {
                "prometheus": [
                    {"port": {"type": "int", "default": 9001}},
                    {"namespace": {"default": "claude"}},
                ]
            },
            {"logging": [{"level": {"default": "INFO"}}]},
        ],
    }
)

logger = logging.getLogger("claude-prometheus")
try:
    logger.setLevel(getattr(logging, conf.logging.level.upper()))
    logger.addHandler(logging.StreamHandler())
except AttributeError as error:
    raise AttributeError(
        f"{conf.logging.level} isn't accepted, only DEBUG, INFO, WARNING, "
        "ERROR and FATAL are accepted"
    ) from error


BASE_URL = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"

# Metrics definitions
claude_tokens = Counter(
    "tokens_total",
    "Total tokens consumed",
    ["type", "model"],
    namespace=conf.prometheus.namespace,
)

claude_requests = Counter(
    "requests_total",
    "Total API requests",
    ["model"],
    namespace=conf.prometheus.namespace,
)

claude_cost = Counter(
    "cost_total_usd",
    "Total cost in USD",
    ["workspace_id"],
    namespace=conf.prometheus.namespace,
)

claude_tokens_current = Gauge(
    "tokens_current",
    "Tokens in current period",
    ["type", "model"],
    namespace=conf.prometheus.namespace,
)

claude_requests_current = Gauge(
    "requests_current",
    "Requests in current period",
    ["model"],
    namespace=conf.prometheus.namespace,
)

claude_cost_current = Gauge(
    "cost_current_usd",
    "Cost in current period",
    ["workspace_id"],
    namespace=conf.prometheus.namespace,
)

claude_exporter_info = Info(
    "exporter",
    "Exporter information",
    namespace=conf.prometheus.namespace,
)


def get_usage_report(
    api_key: str, starting_at: str, ending_at: str
) -> Optional[dict]:
    """Fetch usage report from Claude API."""
    url = f"{BASE_URL}/v1/organizations/usage_report/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
    }
    params = {
        "starting_at": starting_at,
        "ending_at": ending_at,
        "bucket_width": "1h",
        "group_by[]": "model",
    }

    logger.debug("Fetching usage report: %s to %s", starting_at, ending_at)
    try:
        response = requests.get(url, headers=headers, params=params, timeout=60)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        logger.error("Failed to fetch usage report: %s", e)
        return None


def get_cost_report(
    api_key: str, starting_at: str, ending_at: str
) -> Optional[dict]:
    """Fetch cost report from Claude API."""
    url = f"{BASE_URL}/v1/organizations/cost_report"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
    }
    params = {
        "starting_at": starting_at,
        "ending_at": ending_at,
        "group_by[]": "workspace_id",
    }

    logger.debug("Fetching cost report: %s to %s", starting_at, ending_at)
    try:
        response = requests.get(url, headers=headers, params=params, timeout=60)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        logger.error("Failed to fetch cost report: %s", e)
        return None


def process_usage_data(usage_data: dict):
    """Process usage data and update metrics."""
    data_items = usage_data.get("data", [])
    logger.info("Processing %d usage data points", len(data_items))

    for item in data_items:
        model = item.get("model", "unknown")
        input_tokens = item.get("input_tokens", 0)
        output_tokens = item.get("output_tokens", 0)
        cache_read_tokens = item.get("cache_read_input_tokens", 0)
        cache_creation_tokens = item.get("cache_creation_input_tokens", 0)
        num_requests = item.get("num_requests", 0)

        # Update counters
        claude_tokens.labels(type="input", model=model).inc(input_tokens)
        claude_tokens.labels(type="output", model=model).inc(output_tokens)
        claude_tokens.labels(type="cache_read", model=model).inc(
            cache_read_tokens
        )
        claude_tokens.labels(type="cache_creation", model=model).inc(
            cache_creation_tokens
        )
        claude_requests.labels(model=model).inc(num_requests)

        # Update gauges
        claude_tokens_current.labels(type="input", model=model).set(
            input_tokens
        )
        claude_tokens_current.labels(type="output", model=model).set(
            output_tokens
        )
        claude_tokens_current.labels(type="cache_read", model=model).set(
            cache_read_tokens
        )
        claude_tokens_current.labels(type="cache_creation", model=model).set(
            cache_creation_tokens
        )
        claude_requests_current.labels(model=model).set(num_requests)

        logger.debug(
            "Model: %s, Tokens: %d in / %d out, Requests: %d",
            model,
            input_tokens,
            output_tokens,
            num_requests,
        )


def process_cost_data(cost_data: dict):
    """Process cost data and update metrics."""
    data_items = cost_data.get("data", [])
    logger.info("Processing %d cost data points", len(data_items))

    for item in data_items:
        workspace_id = item.get("workspace_id", "default")
        cost_cents = float(item.get("cost", "0"))
        cost_usd = cost_cents / 100.0

        claude_cost.labels(workspace_id=workspace_id).inc(cost_usd)
        claude_cost_current.labels(workspace_id=workspace_id).set(cost_usd)

        logger.debug("Workspace: %s, Cost: $%.2f", workspace_id, cost_usd)


def collect_metrics(api_key: str, lookback_minutes: int) -> bool:
    """Collect all metrics from Claude API."""
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(minutes=lookback_minutes)

    starting_at = start_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    ending_at = end_time.strftime("%Y-%m-%dT%H:%M:%SZ")

    success = True

    # Fetch and process usage data
    usage_data = get_usage_report(api_key, starting_at, ending_at)
    if usage_data:
        process_usage_data(usage_data)
    else:
        success = False

    # Fetch and process cost data
    cost_data = get_cost_report(api_key, starting_at, ending_at)
    if cost_data:
        process_cost_data(cost_data)
    else:
        success = False

    return success


def main():
    info = {
        "loop-period": conf.loop.interval,
        "loop-lookback": conf.loop.lookback,
    }
    daemon_metrics.init(conf.name, info)

    # Set exporter info
    claude_exporter_info.info(
        {
            "version": "0.1.0",
            "scrape_interval": str(conf.loop.interval),
            "lookback_minutes": str(conf.loop.lookback),
        }
    )

    while True:
        loop_context = daemon_metrics.LoopContext(conf.name)
        with loop_context:
            try:
                success = collect_metrics(
                    conf.apikey, conf.loop.lookback
                )
                daemon_metrics.item_result(conf.name, success, "claude_api")
            except Exception:
                logger.exception("Failed to collect metrics")
                daemon_metrics.item_result(conf.name, False, "claude_api")

        if (interval := conf.loop.interval - loop_context.exec_interval) > 0:
            time.sleep(interval)


if __name__ == "__main__":
    logger.info("Starting %s", conf.name)
    start_http_server(conf.prometheus.port)
    main()
