#!/usr/bin/env python3
"""Prepare a Markdown editing copy and publish it locally as a PDF."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile


FIELD = re.compile(r"^([ \t]*(?:[-*+] +)?)([^:：\r\n]+?)([:：][ \t]*)(.*)$")
JOB = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*")
TOKEN = re.compile(r"MDSECRET[0-9a-f]{32}END")


def read_rules(markdown, job):
    rules = {}
    for line in markdown.splitlines():
        if not line.strip().startswith("|"):
            continue
        columns = [column.strip() for column in line.strip().strip("|").split("|")]
        if columns[0] != job:
            continue
        if len(columns) != 3:
            raise ValueError("规则表每行应为项目、原件相对路径、字段名三列。")
        _, filename, label = columns
        if not filename or not label or filename in rules and label in rules[filename]:
            raise ValueError("规则含空值或重复字段。")
        rules.setdefault(filename, []).append(label)
    if len(rules) != 1:
        raise ValueError("每个项目必须配置一份原始 Markdown 和至少一个字段。")
    return next(iter(rules.items()))


def private_path(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".md":
        raise ValueError("原件应为私有目录下的 Markdown。")
    return path


def field_lines(markdown, labels):
    found = {}
    lines = markdown.splitlines()
    for number, line in enumerate(lines):
        match = FIELD.fullmatch(line)
        if not match:
            continue
        prefix, label, separator, value = match.groups()
        if label in labels:
            if label in found or not value.strip():
                raise ValueError("规则配置的字段重复或为空。")
            found[label] = (number, prefix + label + separator, value)
    if set(found) != set(labels):
        raise ValueError("缺少规则配置的单行字段。")
    return lines, found


def prepare(copy, state_path, source_bytes, rules_bytes, labels):
    if copy.exists() or state_path.exists():
        raise ValueError("已有编辑副本或发布状态。请存档之后使用新一轮目录，避免覆盖。")
    markdown = source_bytes.decode("utf-8")
    lines, fields = field_lines(markdown, labels)
    tokens = {label: "MDSECRET" + secrets.token_hex(16) + "END" for label in labels}
    for label, (number, prefix, value) in fields.items():
        lines[number] = prefix + tokens[label]
    sanitized = "\n".join(lines) + "\n"
    if any(value in sanitized for _, _, value in fields.values()):
        raise ValueError("发现已配置凭据仍出现在副本中，请检查重复位置。")
    state = {
        "source": hashlib.sha256(source_bytes).hexdigest(),
        "rules": hashlib.sha256(rules_bytes).hexdigest(),
        "tokens": tokens,
    }
    with state_path.open("x", encoding="utf-8") as output:
        json.dump(state, output)
    try:
        with copy.open("x", encoding="utf-8") as output:
            output.write(sanitized)
    except OSError:
        state_path.unlink()
        raise


def pandoc(args, data, env):
    result = subprocess.run(
        ["pandoc", *args], input=data, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=env, check=True,
    )
    return result.stdout


def inject_ast(node, values, counts):
    if isinstance(node, list):
        for item in node:
            inject_ast(item, values, counts)
    if not isinstance(node, dict):
        return
    if node.get("t") == "Image":
        raise ValueError("客户版暂不接受图片引用。")
    if node.get("t") == "Str":
        def replace_token(match):
            token = match.group()
            counts[token] += 1
            return values[token]

        node["c"] = TOKEN.sub(replace_token, node["c"])
        return
    for value in node.values():
        inject_ast(value, values, counts)


def publish(copy, state_path, source_bytes, rules_bytes, labels, output, office):
    if output.exists():
        raise ValueError("成品已存在，请指定新 PDF 路径。")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state["source"] != hashlib.sha256(source_bytes).hexdigest():
        raise ValueError("原件已变更，请重新准备编辑副本。")
    if state["rules"] != hashlib.sha256(rules_bytes).hexdigest():
        raise ValueError("规则已变更，请重新准备编辑副本。")
    _, original = field_lines(source_bytes.decode("utf-8"), labels)
    edited = copy.read_text(encoding="utf-8")
    _, edited_fields = field_lines(edited, labels)
    values = {token: original[label][2] for label, token in state["tokens"].items()}
    if sorted(TOKEN.findall(edited)) != sorted(values):
        raise ValueError("占位符缺失、重复或未知。")
    if any(edited_fields[label][2] != token for label, token in state["tokens"].items()):
        raise ValueError("占位符必须留在原来的字段。")
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        env = dict(os.environ, TMPDIR=temporary)
        ast = json.loads(pandoc(
            ["-f", "markdown-raw_html-raw_tex-raw_attribute", "-t", "json"],
            edited.encode("utf-8"), env,
        ))
        # Limit document metadata supplied by the edited Markdown to a heading in the body.
        ast["meta"] = {}
        counts = dict.fromkeys(values, 0)
        inject_ast(ast["blocks"], values, counts)
        if any(count != 1 for count in counts.values()):
            raise ValueError("每个占位符要在普通正文中出现一次。")
        folder = Path(temporary)
        document = folder / "document.docx"
        pandoc(
            ["-f", "json", "-o", str(document)],
            json.dumps(ast, ensure_ascii=False).encode("utf-8"), env,
        )
        profile = (folder / "office-profile").as_uri()
        subprocess.run(
            [office, f"-env:UserInstallation={profile}", "--headless",
             "--convert-to", "pdf:writer_pdf_Export", "--outdir", temporary, str(document)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, env=env,
        )
        os.link(folder / "document.pdf", output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "publish"])
    parser.add_argument("--job", required=True)
    parser.add_argument("--private", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--office", default="soffice")
    args = parser.parse_args()
    try:
        os.umask(0o077)
        if not JOB.fullmatch(args.job):
            raise ValueError("项目 ID 只支持字母、数字、下划线和短横线。")
        private = args.private.resolve(strict=True)
        work = args.work.resolve(strict=True)
        if private.is_relative_to(work) or work.is_relative_to(private):
            raise ValueError("私有目录和编辑目录必须独立。")
        rules = private_path(private, "脱敏规则.md")
        rules_bytes = rules.read_bytes()
        filename, labels = read_rules(rules_bytes.decode("utf-8"), args.job)
        source = private_path(private, filename)
        if source == rules:
            raise ValueError("原件必须和规则表分开。")
        source_bytes = source.read_bytes()
        copy = work / f"{args.job}.md"
        state = private / f".{args.job}.publish.json"
        if copy.is_symlink() or state.is_symlink():
            raise ValueError("副本和状态路径禁止使用符号链接。")
        if args.command == "prepare":
            prepare(copy, state, source_bytes, rules_bytes, labels)
        else:
            if not args.output or args.output.suffix.lower() != ".pdf":
                raise ValueError("发布需要指定私有目录中的 PDF 输出。")
            output = args.output.resolve()
            if not output.is_relative_to(private):
                raise ValueError("成品 PDF 必须保存在私有目录。")
            publish(copy, state, source_bytes, rules_bytes, labels, output, args.office)
        print("完成。")
    except ValueError as error:
        if isinstance(error, (UnicodeError, json.JSONDecodeError)):
            parser.exit(1, "失败：文件编码或发布状态有误。\n")
        parser.exit(1, f"失败：{error}\n")
    except (OSError, subprocess.CalledProcessError, KeyError, TypeError):
        parser.exit(1, "失败：请检查路径、权限、发布状态及 Pandoc 和 LibreOffice。\n")


if __name__ == "__main__":
    main()
