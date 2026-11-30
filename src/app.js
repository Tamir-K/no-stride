import * as duckdb from "https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@latest/+esm";

let db;
let conn;

async function initDB() {
  const output = document.getElementById("output-init");
  output.textContent = "Initializing DuckDB...";

  // use WASM bundles from CDN to avoid bundling binary files
  const JSDELIVR_BUNDLES = duckdb.getJsDelivrBundles();
  const bundle = await duckdb.selectBundle(JSDELIVR_BUNDLES);

  // worker requires blob URL since we're loading from CDN
  const worker_url = URL.createObjectURL(
    new Blob([`importScripts("${bundle.mainWorker}");`], {
      type: "text/javascript",
    })
  );
  const worker = new Worker(worker_url);
  const logger = new duckdb.ConsoleLogger();
  db = new duckdb.AsyncDuckDB(logger, worker);
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
  URL.revokeObjectURL(worker_url);

  conn = await db.connect();

  await conn.query('load httpfs;');
  await conn.query("SET s3_url_style = 'vhost';");
  await conn.query("SET s3_endpoint = 's3.amazonaws.com';");
  await conn.query("SET s3_region = 'us-east-1';");
  await conn.query("SET s3_use_ssl = true;");
  await conn.query(`CREATE VIEW siri_vehicle_locations AS
                    SELECT * FROM read_parquet('s3://databus-duckdb/transit_*.parquet');
                    `)

  output.textContent = "DuckDB initialized!";
  document.getElementById("output-container").style.display = "block";
}

// format cell value based on column name and data type
function formatCellValue(value, columnName) {
  if (value === null || value === undefined) {
    return "";
  }

  const lowerCol = columnName.toLowerCase();

  // format Date objects (e.g. from date_trunc) regardless of column name
  if (value instanceof Date) {
    return value.toLocaleDateString();
  }

  // format dates
  if (lowerCol.includes("date")) {
    const date = new Date(value);
    if (!isNaN(date.getTime())) {
      return date.toLocaleDateString();
    }
    return value;
  }

  // strip commas from string values before number conversion
  const cleanValue =
    typeof value === "string" ? value.replace(/,/g, "") : value;

  // format mileage as integer
  if (lowerCol.includes("mileage")) {
    const numValue = Number(cleanValue);
    if (isNaN(numValue)) {
      return "";
    }
    return Math.round(numValue).toLocaleString();
  }

  // format days_between as integer
  if (lowerCol.includes("days")) {
    const numValue = Number(cleanValue);
    if (isNaN(numValue)) {
      return "";
    }
    return Math.round(numValue).toLocaleString();
  }

  // format other numbers to 2 decimal places
  if (typeof value === "number") {
    if (isNaN(value)) {
      return "";
    }
    return value.toFixed(2);
  }

  return value;
}

// convert DuckDB result to HTML table
function resultToTable(result) {
  const rows = result.toArray();

  if (rows.length === 0) {
    return '<pre class="qr-msg"><code>No results.</code></pre>';
  }

  const columns = Object.keys(rows[0]);

  let html = '<div class="table-scroll"><table><thead><tr>';
  columns.forEach((col) => {
    html += `<th>${col}</th>`;
  });
  html += "</tr></thead><tbody>";

  rows.forEach((row) => {
    html += "<tr>";
    columns.forEach((col) => {
      html += `<td>${formatCellValue(row[col], col)}</td>`;
    });
    html += "</tr>";
  });

  html += "</tbody></table></div>";
  return html;
}

// sample queries offered to the user in the interactive section.
// the first group inspects database metadata; the rest analyze the data.
const SAMPLE_QUERIES = [
  {
    label: "List tables",
    sql: `SHOW TABLES;`,
  },
  {
    label: "DuckDB version",
    sql: `PRAGMA version;`,
  },
  {
    label: "DuckDB settings",
    sql: `SELECT name, value, description
FROM duckdb_settings()
ORDER BY name
LIMIT 25;`,
  },
];

// run an arbitrary user-supplied query and render the result table
async function runUserQuery() {
  const textarea = document.getElementById("user-query");
  const resultsContainer = document.getElementById("user-query-results");
  const query = textarea.value.trim();

  if (!query) {
    resultsContainer.innerHTML =
      '<pre class="qr-msg"><code>Enter a query to run.</code></pre>';
    return;
  }

  try {
    const result = await conn.query(query);
    const rows = result.toArray();

    if (rows.length === 0) {
      resultsContainer.innerHTML =
        '<pre class="qr-msg"><code>Query executed successfully (no rows returned).</code></pre>';
      return;
    }

    resultsContainer.innerHTML = resultToTable(result);
  } catch (error) {
    resultsContainer.innerHTML = `<pre class="qr-msg"><code>error: ${error.message}</code></pre>`;
  }
}

// render the sample query buttons and wire up the interactive runner
function initUserQuerySection() {
  const sampleContainer = document.getElementById("sample-queries");

  SAMPLE_QUERIES.forEach(({ label, sql }) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "sample-btn";
    button.textContent = label;
    button.addEventListener("click", () => {
      document.getElementById("user-query").value = sql;
    });
    sampleContainer.appendChild(button);
  });

  document
    .getElementById("run-query-btn")
    .addEventListener("click", runUserQuery);
}

// initialize and run queries after DOM loads
document.addEventListener("DOMContentLoaded", async () => {
  await initDB();

  // wire up the interactive "Try It Yourself" query section
  initUserQuerySection();
});
