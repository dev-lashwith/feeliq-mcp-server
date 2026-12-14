import test from "node:test";
import assert from "node:assert/strict";
import {
  resolveSchema,
  sampleFromSchema,
  classifyToolGroup,
  buildToolNavItems,
  buildCodeSnippet,
} from "../src/features/docs/openapiDocs.mjs";

test("resolveSchema handles cyclic $ref without infinite recursion", () => {
  const schemas = {
    Node: {
      type: "object",
      properties: {
        next: { $ref: "#/components/schemas/Node" },
        day: { type: "string" },
      },
      required: ["day"],
    },
  };
  const sample = sampleFromSchema({ $ref: "#/components/schemas/Node" }, schemas);
  assert.equal(sample.day, "Monday");
  assert.equal(
    resolveSchema({ $ref: "#/components/schemas/Missing" }, schemas).type,
    undefined
  );
});

test("resolveSchema stops on multi-hop cyclic $ref chains", () => {
  const schemas = {
    A: { $ref: "#/components/schemas/B" },
    B: { $ref: "#/components/schemas/A" },
  };
  const resolved = resolveSchema({ $ref: "#/components/schemas/A" }, schemas);
  assert.deepEqual(resolved, {});
});

test("sampleFromSchema respects defaults, types, and required fields", () => {
  const schemas = {
    QueryArgs: {
      type: "object",
      properties: {
        day: { type: "string" },
        start_time: { type: "string" },
        timetable_id: { type: "string" },
        limit: { type: "integer", default: 25 },
        verified_only: { type: "boolean" },
        tags: { type: "array" },
        filters: { type: "object" },
        optional_note: { type: "string" },
      },
      required: ["day", "start_time", "timetable_id", "verified_only", "tags", "filters"],
    },
  };

  const sample = sampleFromSchema(
    { $ref: "#/components/schemas/QueryArgs" },
    { schemas }
  );

  assert.deepEqual(sample, {
    day: "Monday",
    start_time: "09:00",
    timetable_id: "sample_timetable_id",
    limit: 25,
    verified_only: false,
    tags: [],
    filters: {},
  });
});

test("classifyToolGroup maps MCP tools cleanly", () => {
  assert.equal(classifyToolGroup("upload_pdf"), "Ingestion & Documents");
  assert.equal(classifyToolGroup("find_free_faculty"), "Schedule Intelligence");
  assert.equal(classifyToolGroup("export_campus_schedule_report"), "Workbook Exports");
  assert.equal(classifyToolGroup("extract_timetable"), "Extraction & Verification");
  assert.equal(classifyToolGroup("some_custom_tool"), "MCP Tools");
});

test("buildToolNavItems excludes check_backend_status and assigns scopes", () => {
  const openapi = {
    components: {
      schemas: {
        FreeArgs: {
          type: "object",
          properties: { day: { type: "string" } },
          required: ["day"],
        },
      },
    },
    paths: {
      "/mcp/tools/check_backend_status": {
        post: { "x-mcp-tool": "check_backend_status", summary: "Internal" },
      },
      "/mcp/tools/find_free_faculty": {
        post: {
          "x-mcp-tool": "find_free_faculty",
          summary: "Find Free Faculty",
          requestBody: {
            content: {
              "application/json": {
                schema: { $ref: "#/components/schemas/FreeArgs" },
              },
            },
          },
        },
      },
      "/mcp/tools/approve_timetable": {
        post: { "x-mcp-tool": "approve_timetable", summary: "Approve" },
      },
    },
  };

  const items = buildToolNavItems(openapi);
  assert.equal(items.length, 2);
  assert.equal(
    items.some((it) => it.toolName === "check_backend_status"),
    false
  );
  assert.equal(items[0].scope, "read");
  assert.deepEqual(items[0].endpoint.sampleBody, { day: "Monday" });
  assert.equal(items[1].scope, "approve");
});

test("buildCodeSnippet formats curl with Authorization and JSON body", () => {
  const snippet = buildCodeSnippet({
    origin: "https://mcp.example.com",
    method: "POST",
    path: "/mcp/tools/find_free_faculty",
    bodyObj: { day: "Monday" },
    bearerKey: "timetable_live_abc",
  });
  assert.match(snippet, /curl -X POST "https:\/\/mcp\.example\.com\/mcp\/tools\/find_free_faculty"/);
  assert.match(snippet, /Authorization: Bearer timetable_live_abc/);
  assert.match(snippet, /"day": "Monday"/);
});
