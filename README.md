# DuckDB/MotherDuck Comment Generator

Generate AI-powered table and column comments for DuckDB/MotherDuck databases using MotherDuck's Prompt function.

## Features

- 📊 Extract metadata from local DuckDB databases
- 🔬 Sample and summarize table data
- 🤖 Generate AI descriptions for tables and columns using MotherDuck Prompt (GPT-5)
- ⚡ **Batched parallel processing** - Generates 600+ descriptions in ~90 seconds
- 📝 Create SQL COMMENT statements
- 🚀 Apply comments to MotherDuck databases
- 🧪 Dry-run mode for testing
- 🎯 Run individual steps or the entire pipeline
- 🔍 Review and edit descriptions in MotherDuck before applying

## Setup

### 1. Install dependencies using uv

```bash
uv sync
```

### 2. Configure MotherDuck token

Create a `.env` file with your MotherDuck token:

```bash
cp .env.example .env
# Edit .env and add your MotherDuck token
```

Get your token from: https://app.motherduck.com/

## Usage

### Run the complete pipeline

```bash
uv run python generate_comments.py --motherduck-db your_database_name
```

### Run with dry-run mode (recommended first time)

```bash
uv run python generate_comments.py --motherduck-db your_database_name --dry-run
```

### Run individual steps

```bash
# Step 1: Extract metadata
uv run python generate_comments.py --motherduck-db your_db --step extract

# Step 2: Sample data
uv run python generate_comments.py --motherduck-db your_db --step sample

# Step 3: Generate AI descriptions
uv run python generate_comments.py --motherduck-db your_db --step generate

# Step 4: Generate SQL file
uv run python generate_comments.py --motherduck-db your_db --step sql

# Step 5: Apply comments (use --dry-run first!)
uv run python generate_comments.py --motherduck-db your_db --step apply --dry-run
uv run python generate_comments.py --motherduck-db your_db --step apply
```

### Options

- `--db-path`: Path to local DuckDB database (default: `sample_data.db`)
- `--motherduck-db`: MotherDuck database name (required)
- `--dry-run`: Show what would be done without making changes
- `--step`: Which step to run (`all`, `extract`, `sample`, `generate`, `sql`, `apply`)

## Output Files

All output files are created in the `output/` directory:

- `Metadata.json` - Extracted table and column metadata
- `sample_data_{table_name}.csv` - 1% sample of each table
- `summary_{table_name}.csv` - Summary statistics for each table
- `Metadata_with_descriptions.json` - Metadata enriched with AI descriptions
- `apply_comments.sql` - SQL statements to apply comments

## Workflow

1. **Extract Metadata**: Reads table and column information from your local DuckDB database
2. **Sample Data**: Takes 1% sample and generates summaries using DuckDB's SUMMARIZE function
3. **Generate Descriptions**: Uses MotherDuck's Prompt function (GPT-5) to create AI descriptions based on:
   - Table/column names
   - Data types
   - Sample values
   - Summary statistics
   - Existing metadata
   - **Batched for performance**: Makes only 2 queries (1 for tables, 1 for columns) instead of 600+
   - **Parallel processing**: MotherDuck handles parallel GPT-5 API calls automatically
   - **Saves descriptions to `ai_generated_descriptions` table in MotherDuck for review**
4. **Generate SQL**: Creates SQL COMMENT statements from the reviewed descriptions
5. **Apply Comments**: Executes the SQL statements against your MotherDuck database

### Review and Edit Descriptions

After step 3, you can review and edit descriptions in MotherDuck before generating SQL:

```sql
-- View all generated descriptions
SELECT * FROM sample_comments.ai_generated_descriptions
ORDER BY object_type, object_name;

-- Edit a description if needed
UPDATE sample_comments.ai_generated_descriptions
SET description = 'Your updated description here'
WHERE object_name = 'your_table_or_column_name';
```

Step 4 will automatically use the latest descriptions from the database table.

## Performance

The script uses **batched parallel processing** for maximum efficiency:

- **Batching**: Instead of 600+ sequential API calls, it makes just 2 queries
- **Parallel execution**: MotherDuck automatically parallelizes GPT-5 API calls
- **Speed**: Generates descriptions for 8 tables + 600 columns in ~90 seconds
- **Scalability**: Can handle databases with thousands of columns efficiently

### Batch Processing Details

```python
# Instead of:
for each column:
    description = Prompt('describe this column')  # 600+ sequential calls

# The script does:
Prompt('describe all 8 tables at once')   # 1 batched call
Prompt('describe all 600 columns at once')  # 1 batched call
```

MotherDuck handles the parallel API orchestration automatically.

## Example

```bash
# Complete workflow with dry-run
uv run python generate_comments.py --motherduck-db my_analytics_db --dry-run

# If everything looks good, apply the changes
uv run python generate_comments.py --motherduck-db my_analytics_db
```

## Error Handling

The script will stop on any error. If a table fails during processing, fix the issue and run the specific step again using the `--step` flag.

## Requirements

- Python >= 3.11
- DuckDB >= 1.1.0
- MotherDuck account and token
- Local DuckDB database file

## License

MIT

