/**
 * OpenAPI schema resolution, sample payload generation, and MCP tool
 * classification helpers for `/mcp/docs`.
 */

/** @type {Record<string, "read" | "extract" | "approve">} */
export const TOOL_SCOPES = {
  delete_document: "approve",
  delete_timetable: "approve",
  approve_timetable: "approve",
  verify_faculty_extraction: "approve",
  upload_pdf: "extract",
  upload_image: "extract",
  extract_image_or_pdf: "extract",
  set_manual_crop: "extract",
  extract_timetable: "extract",
  analyze_faculty_table: "extract",
  save_timetable_corrections: "extract",
  reindex_schedules: "extract",
};

/**
 * Normalize either `openapi.components` or `openapi.components.schemas` to a flat schema map.
 * @param {any} components
 * @returns {Record<string, any>}
 */
function getSchemaMap(components) {
  if (!components || typeof components !== "object") {
    return {};
  }
  if (
    components.schemas &&
    typeof components.schemas === "object" &&
    typeof components.schemas.type !== "string" &&
    !components.schemas.properties
  ) {
    return components.schemas;
  }
  return components;
}

/**
 * Resolve `$ref` references recursively with a cycle guard.
 * @param {any} schema
 * @param {any} components
 * @param {Set<string>} [visited]
 * @returns {Record<string, any>}
 */
export function resolveSchema(schema, components, visited = new Set()) {
  if (!schema || typeof schema !== "object") {
    return {};
  }

  if (typeof schema.$ref === "string") {
    if (visited.has(schema.$ref)) {
      return {};
    }
    const nextVisited = new Set(visited);
    nextVisited.add(schema.$ref);

    const name = schema.$ref.split("/").pop();
    const schemaMap = getSchemaMap(components);
    const target = name ? schemaMap[name] : undefined;
    if (!target || typeof target !== "object") {
      return {};
    }
    return resolveSchema(target, components, nextVisited);
  }

  return schema;
}

/**
 * Build a sample JSON request payload from a JSON Schema object.
 * @param {any} schema
 * @param {any} components
 * @param {Set<string>} [visited]
 * @returns {Record<string, any>}
 */
export function sampleFromSchema(schema, components, visited = new Set()) {
  if (!schema || typeof schema !== "object") {
    return {};
  }

  const nextVisited = new Set(visited);
  if (typeof schema.$ref === "string") {
    if (nextVisited.has(schema.$ref)) {
      return {};
    }
    nextVisited.add(schema.$ref);
  }

  const resolved = resolveSchema(schema, components, visited);
  const props = resolved.properties || {};
  const required = new Set(Array.isArray(resolved.required) ? resolved.required : []);
  /** @type {Record<string, any>} */
  const out = {};

  for (const [key, rawProp] of Object.entries(props)) {
    const prop = resolveSchema(rawProp, components, nextVisited);
    if (!required.has(key) && prop.default === undefined) {
      continue;
    }

    if (prop.default !== undefined) {
      out[key] = prop.default;
    } else if (prop.type === "integer" || prop.type === "number") {
      out[key] = 0;
    } else if (prop.type === "boolean") {
      out[key] = false;
    } else if (prop.type === "array") {
      out[key] = [];
    } else if (prop.type === "object") {
      out[key] = {};
    } else if (key === "day") {
      out[key] = "Monday";
    } else if (key === "start_time") {
      out[key] = "09:00";
    } else {
      out[key] = `sample_${key}`;
    }
  }

  return out;
}

/**
 * Map an MCP tool name into its documentation sidebar group.
 * @param {string} name
 * @returns {string}
 */
export function classifyToolGroup(name) {
  if (["upload_pdf", "upload_image", "list_documents", "delete_document"].includes(name)) {
    return "Ingestion & Documents";
  }
  if (
    [
      "preview_image",
      "extract_image_or_pdf",
      "list_timetables",
      "get_timetable",
      "get_page_image",
      "set_manual_crop",
      "extract_timetable",
      "analyze_faculty_table",
      "save_timetable_corrections",
      "approve_timetable",
      "verify_faculty_extraction",
      "delete_timetable",
    ].includes(name)
  ) {
    return "Extraction & Verification";
  }
  if (
    [
      "reindex_schedules",
      "query_timetable_slots",
      "find_free_faculty",
      "find_free_rooms",
      "get_faculty_schedule",
      "get_weekly_workload_audit",
      "detect_schedule_clashes",
    ].includes(name)
  ) {
    return "Schedule Intelligence";
  }
  if (typeof name === "string" && name.startsWith("export_")) {
    return "Workbook Exports";
  }
  return "MCP Tools";
}

/**
 * Resolve the auth scope for an MCP tool or HTTP path.
 * @param {string | null | undefined} toolName
 * @param {string} path
 * @returns {"read" | "extract" | "approve" | "public" | "bearer"}
 */
export function getToolScope(toolName, path) {
  if (toolName) {
    return TOOL_SCOPES[toolName] || "read";
  }
  if (path === "/health") {
    return "public";
  }
  return "bearer";
}

/**
 * Convert an OpenAPI JSON document into sidebar nav items, excluding `check_backend_status`.
 * @param {any} openapi
 * @returns {Array<{
 *   id: string;
 *   kind: "tool";
 *   group: string;
 *   title: string;
 *   methodLabel: string;
 *   methodClass: string;
 *   method: string;
 *   path: string;
 *   toolName: string;
 *   scope: "read" | "extract" | "approve" | "public" | "bearer";
 *   op: any;
 *   endpoint: { method: string; path: string; sampleBody: Record<string, any> | null };
 * }>}
 */
export function buildToolNavItems(openapi) {
  const paths = openapi?.paths || {};
  const schemas = openapi?.components?.schemas || {};
  const items = [];

  for (const [path, methods] of Object.entries(paths)) {
    if (!methods || typeof methods !== "object") continue;
    for (const [methodLower, op] of Object.entries(methods)) {
      if (!op || typeof op !== "object") continue;
      const toolName = op["x-mcp-tool"] || null;
      if (!toolName || toolName === "check_backend_status") {
        continue;
      }
      const method = methodLower.toUpperCase();
      const schema = op.requestBody?.content?.["application/json"]?.schema;
      items.push({
        id: `tool-${toolName}`,
        kind: "tool",
        group: classifyToolGroup(toolName),
        title: toolName,
        methodLabel: method,
        methodClass: methodLower.toLowerCase(),
        method,
        path,
        toolName,
        scope: getToolScope(toolName, path),
        op,
        endpoint: {
          method,
          path,
          sampleBody: method === "GET" ? null : sampleFromSchema(schema, schemas),
        },
      });
    }
  }

  return items;
}

/**
 * Format a curl snippet for the request terminal.
 * @param {{ origin: string; method: string; path: string; bodyObj: Record<string, any> | null; bearerKey?: string }} opts
 * @returns {string}
 */
export function buildCodeSnippet({ origin, method, path, bodyObj, bearerKey }) {
  const key = (bearerKey || "").trim() || "YOUR_API_KEY";
  const fullUrl = `${origin}${path}`;
  const hasBody = method !== "GET" && bodyObj !== null;
  const jsonText = hasBody ? JSON.stringify(bodyObj, null, 2) : "";
  const authLine =
    path === "/health" ? "" : ` \\\n  -H "Authorization: Bearer ${key}"`;
  const dataLines = hasBody
    ? ` \\\n  -H "Content-Type: application/json" \\\n  -d '${jsonText}'`
    : "";
  return `curl -X ${method} "${fullUrl}"${authLine}${dataLines}`;
}
