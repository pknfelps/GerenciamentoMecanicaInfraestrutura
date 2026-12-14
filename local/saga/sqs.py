import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, build_opener, Request
from uuid import uuid4


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RUN_DIR = ROOT / ".aws-emulator" / "saga"
MANIFEST = RUN_DIR / "endpoints.json"
ENDPOINT = "https://127.0.0.1:9297"
REGION = "us-east-1"
ACCOUNT = "000000000000"


def compose(*args, quiet=False):
    return subprocess.run(
        ["docker", "compose", "-f", str(HERE / "compose.yaml"), "-p", "mecanica-saga",
         "--profile", "saga", *args], check=True, capture_output=quiet,
    )


def wait_until_ready():
    deadline = time.monotonic() + 45
    last_error = None
    files = ("ca.pem", "config", "emulator_credentials")
    container_state = "/home/emulator/.aws/emulator/9297"
    while time.monotonic() < deadline:
        try:
            for name in files:
                if not (RUN_DIR / name).is_file():
                    contents = compose("exec", "-T", "aws-emulator", "cat",
                                       f"{container_state}/{name}", quiet=True).stdout
                    (RUN_DIR / name).write_bytes(contents)
            context = ssl.create_default_context(cafile=str(RUN_DIR / "ca.pem"))
            opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
            request = Request(ENDPOINT + "/__admin/health")
            with opener.open(request, timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, URLError, subprocess.CalledProcessError) as error:
            last_error = error
        time.sleep(1)
    raise RuntimeError(f"AWS Emulator indisponível em {ENDPOINT}: {last_error}")


def aws(*args):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("AWS_")}
    env.update(
        AWS_CONFIG_FILE=str(RUN_DIR / "config"),
        AWS_SHARED_CREDENTIALS_FILE=str(RUN_DIR / "emulator_credentials"),
        AWS_EC2_METADATA_DISABLED="true",
        AWS_CLI_AUTO_PROMPT="off",
        AWS_MAX_ATTEMPTS="1",
        NO_PROXY="127.0.0.1,localhost",
        no_proxy="127.0.0.1,localhost",
    )
    completed = subprocess.run(
        ["aws", "--endpoint-url", ENDPOINT, "--region", REGION, "--ca-bundle", str(RUN_DIR / "ca.pem"),
         "--no-cli-pager", "--cli-connect-timeout", "3", "--cli-read-timeout", "8", "--output", "json", *args],
        env=env, check=True, capture_output=True, text=True, encoding="utf-8",
    )
    return json.loads(completed.stdout) if completed.stdout.strip() else {}


def sqs(action, *args):
    return aws("sqs", action, *args)


def queue_url(name):
    payload = sqs("get-queue-url", "--queue-name", name)
    path = urlsplit(payload["QueueUrl"]).path
    if path != f"/{ACCOUNT}/{name}":
        raise RuntimeError(f"URL inesperada para a fila local {name}: {path}")
    return ENDPOINT + path


def create_queue(name, attributes):
    sqs("create-queue", "--queue-name", name, "--attributes", json.dumps(attributes))
    return queue_url(name)


def queue_attributes(url, *names):
    return sqs("get-queue-attributes", "--queue-url", url, "--attribute-names", *names)["Attributes"]


def prepare_queues(include_email=False):
    if aws("sts", "get-caller-identity")["Account"] != ACCOUNT:
        raise RuntimeError("O endpoint não retornou a conta local do AWS Emulator.")
    if sqs("list-queues").get("QueueUrls"):
        raise RuntimeError("O perfil iniciou com filas existentes.")

    routing = json.loads((ROOT / "config/sqs-queues.json").read_text(encoding="utf-8"))
    if routing["queue_type"] != "standard":
        raise RuntimeError("O perfil da Saga espera filas Standard no mapa.")

    queues = {}
    for key, queue in routing["queues"].items():
        if not queue["saga"] and not (include_email and key == "email"):
            continue

        name = "mecanica-local-" + queue["name_suffix"]
        dlq_name = "mecanica-local-" + queue["dlq_suffix"]
        dlq_url = create_queue(dlq_name, {
            "MessageRetentionPeriod": str(routing["dlq_retention_seconds"]),
            "SqsManagedSseEnabled": "true",
        })
        dlq_arn = queue_attributes(dlq_url, "QueueArn")["QueueArn"]
        redrive = {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": routing["max_receive_count"]}
        visibility = str(routing["visibility_timeout_seconds"])
        polling = str(routing["receive_wait_time_seconds"])
        retention = str(routing["message_retention_seconds"])
        url = create_queue(name, {
            "VisibilityTimeout": visibility,
            "ReceiveMessageWaitTimeSeconds": polling,
            "MessageRetentionPeriod": retention,
            "SqsManagedSseEnabled": "true",
            "RedrivePolicy": json.dumps(redrive),
        })

        source = queue_attributes(url, "All")
        source_arn = source["QueueArn"]
        allowed = {"redrivePermission": "byQueue", "sourceQueueArns": [source_arn]}
        sqs("set-queue-attributes", "--queue-url", dlq_url, "--attributes",
            json.dumps({"RedriveAllowPolicy": json.dumps(allowed)}))
        actual_redrive = json.loads(source["RedrivePolicy"])
        dead = queue_attributes(dlq_url, "All")
        if (actual_redrive["deadLetterTargetArn"] != dlq_arn
            or int(actual_redrive["maxReceiveCount"]) != routing["max_receive_count"]
            or source.get("FifoQueue", "false") != "false" or dead.get("FifoQueue", "false") != "false"
            or source["VisibilityTimeout"] != visibility or source["ReceiveMessageWaitTimeSeconds"] != polling
            or source["MessageRetentionPeriod"] != retention
            or dead["MessageRetentionPeriod"] != str(routing["dlq_retention_seconds"])
            or json.loads(dead["RedriveAllowPolicy"]) != allowed):
            raise RuntimeError(f"Os atributos de {name} ou da DLQ divergem do mapa.")

        queues[key] = {"queue_url": url, "queue_arn": source_arn, "dlq_url": dlq_url, "dlq_arn": dlq_arn}

    routes = {
        message: queues[route["queue"]]["queue_url"]
        for message, route in routing["routes"].items()
        if route["producer"] in queues and route["queue"] in queues
    }
    return {
        "endpoint": ENDPOINT,
        "region": REGION,
        "credentials_file": str(RUN_DIR / "emulator_credentials"),
        "config_file": str(RUN_DIR / "config"),
        "ca_bundle": str(RUN_DIR / "ca.pem"),
        "max_receive_count": routing["max_receive_count"],
        "queues": queues,
        "routes": routes,
    }


def event_body(message_type, **fields):
    return {
        "message_id": str(uuid4()), "message_type": message_type, "schema_version": 1,
        "order_id": str(uuid4()), "quote_version": 1, **fields,
    }


def receive(url, wait=1):
    messages = sqs("receive-message", "--queue-url", url, "--max-number-of-messages", "1",
                   "--wait-time-seconds", str(wait),
                   "--message-system-attribute-names", "ApproximateReceiveCount").get("Messages", [])
    return messages[0] if messages else None


def require_message(url, body):
    message = receive(url)
    if message is None or json.loads(message["Body"]) != body:
        raise RuntimeError(f"Mensagem {body['message_id']} não recebida como esperado em {url}.")
    return message


def acknowledge(url, message):
    sqs("delete-message", "--queue-url", url, "--receipt-handle", message["ReceiptHandle"])


def make_visible(url, message):
    sqs("change-message-visibility", "--queue-url", url,
        "--receipt-handle", message["ReceiptHandle"], "--visibility-timeout", "0")


def smoke(profile):
    def publish(url, body):
        sqs("send-message", "--queue-url", url, "--message-body", json.dumps(body))

    now = datetime.now(timezone.utc).isoformat()
    samples = [
        event_body("QuoteIssued", operation_id=str(uuid4()), issued_at=now),
        event_body("QuoteRejected", lock_operation_id=str(uuid4()), decided_at=now),
        event_body("GenerateQuote", operation_id=str(uuid4())),
    ]
    for body in samples:
        event = body["message_type"]
        url = profile["routes"][event]
        publish(url, body)
        acknowledge(url, require_message(url, body))
        if receive(url) is not None:
            raise RuntimeError(f"{url} entregou uma mensagem já confirmada.")
        print(f"Envio, recebimento e confirmação de {event} em {url}.", flush=True)

    body = event_body("GenerateQuote", operation_id=str(uuid4()))
    origin = profile["queues"]["pagamento"]
    url, dlq = origin["queue_url"], origin["dlq_url"]
    publish(url, body)
    for expected in range(1, profile["max_receive_count"] + 1):
        received = require_message(url, body)
        actual = int(received["Attributes"]["ApproximateReceiveCount"])
        if actual != expected:
            raise RuntimeError(f"Recebimento {expected} reportado como {actual}.")
        make_visible(url, received)

    if receive(url) is not None:
        raise RuntimeError("A origem entregou uma mensagem além do limite de recebimentos.")
    make_visible(dlq, require_message(dlq, body))
    print(f"DLQ após {profile['max_receive_count']} recebimentos. {body['message_id']}", flush=True)

    sqs("start-message-move-task", "--source-arn", origin["dlq_arn"],
        "--max-number-of-messages-per-second", "1")
    returned = None
    for _ in range(10):
        returned = receive(url)
        if returned is not None:
            break
    if returned is None or json.loads(returned["Body"]) != body:
        raise RuntimeError("O redrive não devolveu o mesmo evento à origem.")
    acknowledge(url, returned)
    if receive(dlq) is not None:
        raise RuntimeError("A DLQ continua com mensagens após o redrive.")
    print(f"Redrive de {dlq} para {url}. message_id={body['message_id']}", flush=True)


def clear_files():
    for name in ("endpoints.json", "ca.pem", "config", "emulator_credentials"):
        (RUN_DIR / name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Perfil Docker de mensageria da Saga.")
    commands = parser.add_subparsers(dest="command", required=True)
    up = commands.add_parser("up", help="Recria o emulador e inicia as filas vazias.")
    up.add_argument("--smoke", action="store_true", help="Testa envio, recebimento, DLQ e redrive.")
    up.add_argument("--include-email", action="store_true", help="Inclui a fila operacional de e-mail e sua DLQ.")
    commands.add_parser("down", help="Encerra o perfil e descarta as filas locais.")
    args = parser.parse_args()

    if args.command == "down":
        compose("down")
        clear_files()
        return

    RUN_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    compose("build", "--pull", "--no-cache")
    clear_files()

    try:
        compose("up", "-d", "--no-build", "--force-recreate")
        wait_until_ready()
        profile = prepare_queues(include_email=args.include_email)
        if args.smoke:
            smoke(profile)
        MANIFEST.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
        print(f"Filas locais disponíveis. {MANIFEST}", flush=True)
    except (Exception, KeyboardInterrupt):
        try:
            compose("down")
        finally:
            clear_files()
        raise


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print(error.stderr.strip() if error.stderr else f"Comando falhou ({error.returncode}).", file=sys.stderr)
        sys.exit(error.returncode)
    except (OSError, RuntimeError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
