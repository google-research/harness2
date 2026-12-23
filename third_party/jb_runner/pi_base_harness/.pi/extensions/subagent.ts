/**
 * Subagent tool for the Harness^2 pi base harness (c5).
 *
 * Delegates a bounded task to a named agent from `.pi/agents/<name>.md` and runs it in an
 * isolated `pi -p --mode json` child process, returning only its final message.
 * Shipped in the editable `.pi/extensions/` surface, so a proposal may replace it.
 */

import { spawn } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

interface AgentDef {
	name: string;
	description: string;
	model?: string;
	systemPrompt: string;
}

function loadAgents(cwd: string): AgentDef[] {
	const dir = path.join(cwd, ".pi", "agents");
	if (!fs.existsSync(dir)) return [];
	const out: AgentDef[] = [];
	for (const entry of fs.readdirSync(dir).sort()) {
		if (!entry.endsWith(".md")) continue;
		const file = path.join(dir, entry);
		if (!fs.statSync(file).isFile()) continue;
		const raw = fs.readFileSync(file, "utf-8");
		const m = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/);
		const fm = m ? m[1] : "";
		const body = m ? raw.slice(m[0].length) : raw;
		const field = (k: string): string | undefined => {
			const hit = fm.match(new RegExp(`^${k}:\\s*(.+)$`, "m"));
			return hit ? hit[1].trim().replace(/^["']|["']$/g, "") : undefined;
		};
		const name = field("name");
		const description = field("description");
		if (!name || !description) continue;
		out.push({ name, description, model: field("model"), systemPrompt: body.trim() });
	}
	return out;
}

function piInvocation(args: string[]): { command: string; args: string[] } {
	const script = process.argv[1];
	const virtual =
		script !== undefined &&
		(script.startsWith("/$bunfs/root/") || /^[A-Za-z]:[\\/]~BUN[\\/]root[\\/]/.test(script));
	if (script && !virtual && fs.existsSync(script)) {
		return { command: process.execPath, args: [script, ...args] };
	}
	const base = path.basename(process.execPath).toLowerCase();
	if (!/^(node|bun)(\.exe)?$/.test(base)) return { command: process.execPath, args };
	return { command: "pi", args };
}

function runSubagent(
	cwd: string,
	agent: AgentDef,
	task: string,
	modelOverride: string | undefined,
	timeoutMs: number,
	signal?: AbortSignal,
): Promise<string> {
	return new Promise((resolve, reject) => {
		const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "pi-subagent-"));
		const sysFile = path.join(tmp, "AGENT.md");
		fs.writeFileSync(sysFile, agent.systemPrompt, "utf-8");
		const args = [
			"--mode",
			"json",
			"-p",
			"--no-session",
			"--no-mcp",
			"--offline",
			"--no-extensions",
			"--no-skills",
			"--no-prompt-templates",
			"--no-themes",
			"--no-context-files",
			"--append-system-prompt",
			sysFile,
		];
		const model = modelOverride || agent.model;
		if (model) args.push("--model", model);
		args.push("--", task);
		const inv = piInvocation(args);
		const proc = spawn(inv.command, inv.args, {
			cwd,
			env: process.env,
			stdio: ["ignore", "pipe", "pipe"],
		});
		let out = "";
		let err = "";
		const timer = setTimeout(() => {
			proc.kill("SIGTERM");
		}, timeoutMs);
		const onAbort = () => proc.kill("SIGTERM");
		signal?.addEventListener("abort", onAbort, { once: true });
		proc.stdout.on("data", (d) => {
			out += String(d);
		});
		proc.stderr.on("data", (d) => {
			err += String(d);
		});
		proc.on("error", (e) => {
			clearTimeout(timer);
			signal?.removeEventListener("abort", onAbort);
			try {
				fs.rmSync(tmp, { recursive: true, force: true });
			} catch {
				/* best effort */
			}
			reject(e);
		});
		proc.on("close", (code) => {
			clearTimeout(timer);
			signal?.removeEventListener("abort", onAbort);
			try {
				fs.rmSync(tmp, { recursive: true, force: true });
			} catch {
				/* best effort */
			}
			let last = "";
			for (const line of out.split("\n")) {
				const l = line.trim();
				if (!l.startsWith("{")) continue;
				try {
					const ev = JSON.parse(l);
					const msg = ev?.message;
					if (ev?.type === "message_end" && msg?.role === "assistant" && msg?.stopReason !== "error") {
						const c = msg.content;
						let text = "";
						if (typeof c === "string") text = c;
						else if (Array.isArray(c)) {
							text = c
								.filter((b: { type?: string }) => b?.type === "text")
								.map((b: { text?: string }) => b.text ?? "")
								.join("\n");
						}
						if (text.trim()) last = text;
					}
				} catch {
					/* tolerate junk lines */
				}
			}
			if (last.trim()) resolve(last);
			else reject(new Error(`subagent ${agent.name} produced no reply (rc=${code}): ${err.slice(-300)}`));
		});
	});
}

export default function (pi: ExtensionAPI) {
	pi.registerTool({
		name: "subagent",
		label: "Subagent",
		description:
			"Delegate a bounded task to a named agent from .pi/agents/<name>.md, run in an isolated pi process. Use when the sub-task's input is large and its answer is small.",
		promptSnippet: "Run a named .pi/agents/<name>.md subagent in its own pi process",
		promptGuidelines: [
			"Use subagent with an agent name from .pi/agents/ for a bounded sub-task whose input is large and whose answer is small.",
		],
		parameters: Type.Object({
			agent: Type.String({ description: "Agent name from .pi/agents/<name>.md" }),
			task: Type.String({
				description: "The complete task for the subagent; it cannot see this conversation.",
			}),
			model: Type.Optional(
				Type.String({ description: "Optional model override as provider/model." }),
			),
		}),
		async execute(_toolCallId, params, signal, _onUpdate, ctx) {
			const cwd = (ctx as { cwd?: string } | undefined)?.cwd || process.cwd();
			const agents = loadAgents(cwd);
			const agent = agents.find((a) => a.name === params.agent);
			if (!agent) {
				return {
					content: [
						{
							type: "text",
							text: `Unknown subagent ${params.agent}. Available: ${agents.map((a) => a.name).join(", ") || "none"}`,
						},
					],
					details: { error: "unknown-agent" },
				};
			}
			try {
				const reply = await runSubagent(cwd, agent, params.task, params.model, 600_000, signal);
				return { content: [{ type: "text", text: reply }], details: { agent: agent.name } };
			} catch (e: unknown) {
				const message = e instanceof Error ? e.message : String(e);
				return {
					content: [{ type: "text", text: `Subagent failed: ${message}` }],
					details: { error: message },
				};
			}
		},
	});
}
