const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { after, before, test } = require("node:test");

process.env.ADMIN_API_TOKEN = "dataset-integration-test-token";
process.env.DATASET_PROCESSOR = "simple";
const app = require("../src/app");
const projectRoot = path.resolve(__dirname, "../..");
const csvPath = path.join(projectRoot, "processing-engine/simple-cleaner/class-demo-inputs/customer_contacts.csv");
const jsonPath = path.join(projectRoot, "backend/test/fixtures/contacts.json");
const outputRoot = path.join(projectRoot, "processing-engine/data/output");
const generatedFiles = ["cleaned.csv", "review.csv", "summary.txt"];

let server;
let baseUrl;
let csvJobId;
let jsonJobId;

before(async () => {
  server = app.listen(0, "127.0.0.1");
  await new Promise((resolve, reject) => {
    server.once("listening", resolve);
    server.once("error", reject);
  });
  baseUrl = "http://127.0.0.1:" + server.address().port + "/api/v1/datasets";
});

after(async () => {
  if (server) await new Promise((resolve) => server.close(resolve));
  for (const jobId of [csvJobId, jsonJobId]) {
    if (jobId) fs.rmSync(path.join(outputRoot, jobId), { recursive: true, force: true });
  }
});

const auth = () => ({ "x-admin-token": process.env.ADMIN_API_TOKEN });

test("dataset routes require admin authentication", async () => {
  const response = await fetch(baseUrl + "/upload", { method: "POST" });
  assert.equal(response.status, 401);
});

test("CSV upload cleans the demo data and creates three results", async () => {
  const body = new FormData();
  body.append("file", new Blob([fs.readFileSync(csvPath)]), "customers.csv");
  const response = await fetch(baseUrl + "/upload", {
    method: "POST",
    headers: auth(),
    body,
  });
  const result = await response.json();

  assert.equal(response.status, 200);
  assert.equal(result.success, true);
  assert.match(result.jobId, /^[0-9a-f-]{36}$/i);
  assert.deepEqual(result.generatedFiles, generatedFiles);
  assert.equal(result.results.metadata.total_records, 6);
  assert.equal(result.results.metadata.total_columns, 7);
  assert.equal(result.results.report.duplicate_records_removed, 1);
  assert.equal(result.results.report.missing_values_handled, 1);
  assert.equal(result.results.report.rows_flagged, 1);
  csvJobId = result.jobId;

  for (const filename of generatedFiles) {
    assert.ok(fs.existsSync(path.join(outputRoot, csvJobId, filename)), filename + " exists");
  }
});

test("job retrieval and safe downloads include cleaned data and review notes", async () => {
  const resultResponse = await fetch(baseUrl + "/" + csvJobId, { headers: auth() });
  assert.equal(resultResponse.status, 200);
  const result = await resultResponse.json();
  assert.deepEqual(result.generatedFiles, generatedFiles);
  assert.equal(result.results.report.rows_after, 6);

  const fileResponse = await fetch(baseUrl + "/" + csvJobId + "/files/cleaned.csv", {
    headers: auth(),
  });
  assert.equal(fileResponse.status, 200);
  const cleanedCsv = await fileResponse.text();
  assert.match(cleanedCsv, /anish\.pun@gmail\.com,Anish Pun,\+82 10 1234 5678,2026-03-05,CUST-001,Seoul/);
  assert.equal(cleanedCsv.trim().split(/\r?\n/).length, 7);
  assert.doesNotMatch(cleanedCsv, /05\/03\/2026|31\/02\/2026|1\.23E\+05/);

  const reviewResponse = await fetch(baseUrl + "/" + csvJobId + "/files/review.csv", {
    headers: auth(),
  });
  assert.equal(reviewResponse.status, 200);
  const review = await reviewResponse.text();
  assert.match(review, /exact_duplicate_removed/);

  const summaryResponse = await fetch(baseUrl + "/" + csvJobId + "/files/summary.txt", {
    headers: auth(),
  });
  assert.equal(summaryResponse.status, 200);
  assert.match(await summaryResponse.text(), /Rows kept: 6/);

  const unsafeResponse = await fetch(
    baseUrl + "/" + csvJobId + "/files/%2E%2E%2F%2E%2E%2Fbackend%2Fpackage.json",
    { headers: auth() },
  );
  assert.equal(unsafeResponse.status, 404);
});

test("JSON upload becomes a readable CSV result", async () => {
  const body = new FormData();
  body.append("file", new Blob([fs.readFileSync(jsonPath)]), "contacts.json");
  const response = await fetch(baseUrl + "/upload", {
    method: "POST",
    headers: auth(),
    body,
  });
  const result = await response.json();

  assert.equal(response.status, 200);
  assert.deepEqual(result.generatedFiles, generatedFiles);
  assert.equal(result.results.metadata.total_records, 2);
  assert.equal(result.results.report.duplicate_records_removed, 1);
  jsonJobId = result.jobId;

  const download = await fetch(baseUrl + "/" + jsonJobId + "/files/cleaned.csv", {
    headers: auth(),
  });
  assert.equal(download.status, 200);
  assert.match(await download.text(), /000201,Lee Min-Ji,\+82 10 9876 5432,2026-05-09,Seoul,04524/);
});

test("unsupported uploads are rejected", async () => {
  const body = new FormData();
  body.append("file", new Blob(["not supported"]), "notes.txt");
  const response = await fetch(baseUrl + "/upload", {
    method: "POST",
    headers: auth(),
    body,
  });
  assert.equal(response.status, 400);
});

test("admin token verification accepts the configured token and rejects another value", async () => {
  const endpoint = baseUrl.replace("/datasets", "/auth/verify");
  const accepted = await fetch(endpoint, { method: "POST", headers: auth() });
  assert.equal(accepted.status, 200);

  const rejected = await fetch(endpoint, {
    method: "POST",
    headers: { "x-admin-token": "wrong-demo-token" },
  });
  assert.equal(rejected.status, 401);
});
