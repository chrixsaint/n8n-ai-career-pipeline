const fs = require('fs');

const env = fs.readFileSync('./.env', 'utf8');

for (const line of env.split(/\r?\n/)) {
  const m = line.match(/^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/);
  if (m) {
    process.env[m[1]] = m[2].replace(/^['"]|['"]$/g, '');
  }
}

const BASE_URL = 'http://127.0.0.1:20128/v1';

const API_KEY =
  process.env.OMNIROTER_API_KEY ||
  process.env.OMNIROUTE_KEY ||
  process.env.N8N_OMNIROUTE_API_KEY;

if (!API_KEY) {
  console.error('ERROR: OMNIROTER_API_KEY was not found in .env');
  process.exit(1);
}

const TIMEOUT_MS = 45000;
const REPEATS = 5;

async function request(path, body, timeoutMs = TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${BASE_URL}${path}`, {
      method: 'POST',
      signal: controller.signal,
      headers: {
        Authorization: `Bearer ${API_KEY}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify(body)
    });

    const text = await response.text();

    let parsed;

    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }

    return {
      status: response.status,
      ok: response.ok,
      body: parsed
    };
  } catch (error) {
    return {
      status: 0,
      ok: false,
      body: {
        error: error.name === 'AbortError'
          ? 'TIMEOUT'
          : error.message
      }
    };
  } finally {
    clearTimeout(timer);
  }
}

async function getModels() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);

  try {
    const response = await fetch(`${BASE_URL}/models`, {
      headers: {
        Authorization: `Bearer ${API_KEY}`
      },
      signal: controller.signal
    });

    const body = await response.json();

    if (!response.ok) {
      throw new Error(JSON.stringify(body));
    }

    return body.data || [];
  } finally {
    clearTimeout(timer);
  }
}

function classifyModel(id) {
  const lower = id.toLowerCase();

  if (
    lower.includes('flux.') ||
    lower.includes('/flux') ||
    lower.includes('image')
  ) {
    return 'image';
  }

  if (
    lower.includes('whisper') ||
    lower.includes('parakeet') ||
    lower.includes('asr') ||
    lower.includes('speech') ||
    lower.includes('tts') ||
    lower.includes('tacotron') ||
    lower.includes('fastpitch')
  ) {
    return 'audio';
  }

  if (
    lower.includes('embed') ||
    lower.includes('embedding')
  ) {
    return 'embedding';
  }

  if (
    lower.includes('rerank') ||
    lower.includes('ranker')
  ) {
    return 'reranker';
  }

  return 'chat-candidate';
}

function extractText(body) {
  const message = body?.choices?.[0]?.message;

  if (!message) {
    return '';
  }

  // Normal chat model
  if (typeof message.content === 'string') {
    return message.content;
  }

  // Some reasoning models may expose final output elsewhere.
  if (typeof message.output_text === 'string') {
    return message.output_text;
  }

  return '';
}

function hasUsableResponse(body) {
  const choice = body?.choices?.[0];
  const message = choice?.message;

  if (!choice || !message) {
    return false;
  }

  const content =
    typeof message.content === 'string'
      ? message.content.trim()
      : '';

  const reasoning =
    typeof message.reasoning_content === 'string'
      ? message.reasoning_content.trim()
      : '';

  return content.length > 0 || reasoning.length > 0;
}

function errorText(body) {
  if (!body) return 'Unknown error';

  if (typeof body === 'string') return body;

  return (
    body?.error?.message ||
    body?.error?.code ||
    body?.error ||
    JSON.stringify(body)
  );
}

async function basicTest(model) {
  const started = Date.now();

  const result = await request('/chat/completions', {
    model,
    messages: [
      {
        role: 'user',
        content:
          'Give a concise answer to this question: What is 2 + 2?'
      }
    ],
    max_tokens: 200
  });

  const latency = Date.now() - started;
  const content = extractText(result.body).trim();

  const usable = result.ok && hasUsableResponse(result.body);

  return {
    status: result.status,
    latency,
    content,
    finish_reason:
      result.body?.choices?.[0]?.finish_reason || null,
    reasoning_detected:
      typeof result.body?.choices?.[0]?.message?.reasoning_content ===
      'string',
    passed: usable,
    error: result.ok
      ? (usable ? null : 'No usable model response')
      : errorText(result.body)
  };
}

async function jsonTest(model) {
  const started = Date.now();

  const result = await request('/chat/completions', {
    model,
    messages: [
      {
        role: 'system',
        content:
          'Return ONLY valid JSON. No markdown. No explanation.'
      },
      {
        role: 'user',
        content:
          'Return exactly this JSON object: {"ok":true,"test":"json"}'
      }
    ],
    max_tokens: 500
  });

  const latency = Date.now() - started;
  const content = extractText(result.body).trim();

  let parsed = null;
  let validJson = false;

  try {
    parsed = JSON.parse(content);
    validJson =
      parsed &&
      parsed.ok === true &&
      parsed.test === 'json';
  } catch {}

  return {
    status: result.status,
    latency,
    content,
    passed: result.ok && validJson,
    error: result.ok ? null : errorText(result.body)
  };
}

async function reliabilityTest(model) {
  const runs = [];

  for (let i = 1; i <= REPEATS; i++) {
    const started = Date.now();

    const result = await request('/chat/completions', {
      model,
      messages: [
        {
          role: 'user',
          content: 'Answer briefly: What is 3 + 3?'
        }
      ],
      max_tokens: 200
    });

    const latency = Date.now() - started;
    const content = extractText(result.body).trim();

    runs.push({
      run: i,
      status: result.status,
      latency,
      passed: result.ok && hasUsableResponse(result.body),
      error: result.ok ? null : errorText(result.body)
    });

    process.stdout.write(
      `    run ${i}/${REPEATS}: ${
        result.ok && hasUsableResponse(result.body)
          ? `PASS ${latency} ms`
          : `FAIL ${result.status || 'ERR'} — ${errorText(result.body)}`
      }\n`
    );
  }

  const successful = runs.filter(r => r.passed);
  const successRate = successful.length / REPEATS;

  const averageLatency =
    successful.length
      ? Math.round(
          successful.reduce((sum, r) => sum + r.latency, 0) /
          successful.length
        )
      : null;

  return {
    runs,
    successRate,
    averageLatency,
    passed: successRate === 1
  };
}

async function main() {
  const provider = process.argv[2];

  console.log('\n=== OmniRoute Provider Model Test Bench ===\n');

  if (!provider) {
    console.log(
      'Usage: node test-omniroute-models.js <provider>'
    );
    console.log(
      'Example: node test-omniroute-models.js nvidia\n'
    );
    return;
  }

  const models = await getModels();

  const selected = models.filter(model => {
    const id = model.id || '';
    return id === provider || id.startsWith(`${provider}/`);
  });

  if (!selected.length) {
    console.error(`No models found for provider: ${provider}`);
    process.exit(1);
  }

  console.log(`Discovered ${models.length} total models.`);
  console.log(
    `Testing ${selected.length} models for provider "${provider}".\n`
  );

  const report = {
    provider,
    started_at: new Date().toISOString(),
    models_discovered: selected.length,
    results: []
  };

  for (let i = 0; i < selected.length; i++) {
    const model = selected[i].id;
    const type = classifyModel(model);

    console.log(
      `[${i + 1}/${selected.length}] ${model}`
    );

    if (type !== 'chat-candidate') {
      console.log(`  SKIP — classified as ${type}\n`);

      report.results.push({
        model,
        type,
        basic: null,
        json: null,
        reliability: null,
        final_status: `SKIPPED_${type.toUpperCase()}`
      });

      continue;
    }

    console.log('  Basic chat test...');

    const basic = await basicTest(model);

    if (!basic.passed) {
      console.log(
        `  FAIL — ${basic.status || 'ERR'} — ${basic.error || 'unexpected response'}\n`
      );

      report.results.push({
        model,
        type,
        basic,
        json: null,
        reliability: null,
        final_status: 'BASIC_FAIL'
      });

      continue;
    }

    console.log(`  PASS — ${basic.latency} ms`);

    console.log('  JSON test...');

    const json = await jsonTest(model);

    if (json.passed) {
      console.log(`  PASS — ${json.latency} ms`);
    } else {
      console.log(
        `  FAIL — ${json.status || 'ERR'} — invalid JSON response`
      );
    }

    console.log(`  Reliability test (${REPEATS} runs)...`);

    const reliability = await reliabilityTest(model);

    console.log(
      `  Reliability: ${Math.round(
        reliability.successRate * 100
      )}%` +
      (
        reliability.averageLatency
          ? ` — avg ${reliability.averageLatency} ms`
          : ''
      )
    );

    let finalStatus;

    if (
      basic.passed &&
      json.passed &&
      reliability.passed
    ) {
      finalStatus = 'PRODUCTION_CANDIDATE';
    } else if (basic.passed) {
      finalStatus = 'BASIC_PASS_NEEDS_REVIEW';
    } else {
      finalStatus = 'FAIL';
    }

    console.log(`  FINAL: ${finalStatus}\n`);

    report.results.push({
      model,
      type,
      basic,
      json,
      reliability,
      final_status: finalStatus
    });
  }

  report.finished_at = new Date().toISOString();

  const safeFilename =
    `omniroute-${provider}-report-${Date.now()}.json`;

  fs.writeFileSync(
    safeFilename,
    JSON.stringify(report, null, 2)
  );

  const candidates = report.results.filter(
    r => r.final_status === 'PRODUCTION_CANDIDATE'
  );

  console.log('\n========================================');
  console.log('FINAL PROVIDER REPORT');
  console.log('========================================\n');

  console.log(`Provider: ${provider}`);
  console.log(`Models discovered: ${selected.length}`);
  console.log(
    `Production candidates: ${candidates.length}`
  );

  if (candidates.length) {
    console.log('\nPRODUCTION CANDIDATES:\n');

    candidates.forEach(r => {
      console.log(
        `✓ ${r.model}` +
        ` | basic ${r.basic.latency} ms` +
        ` | JSON ${r.json.latency} ms` +
        ` | avg ${r.reliability.averageLatency} ms`
      );
    });
  } else {
    console.log('\nNo models passed every test.');
  }

  console.log(`\nFull report saved to: ${safeFilename}\n`);
}

main().catch(error => {
  console.error('\nFatal error:', error);
  process.exit(1);
});
