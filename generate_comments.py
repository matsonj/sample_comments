#!/usr/bin/env python3
"""
Generate and apply AI-powered table/column comments for DuckDB/MotherDuck databases.
"""

import json
import os
from pathlib import Path
from typing import Optional

import click
import duckdb
import pandas as pd
from dotenv import load_dotenv


# Load environment variables
load_dotenv()

OUTPUT_DIR = Path("output")


def ensure_output_dir():
    """Create output directory if it doesn't exist."""
    OUTPUT_DIR.mkdir(exist_ok=True)


def extract_metadata(db_path: str) -> dict:
    """
    Step 1: Extract table and column metadata from DuckDB database.
    
    Args:
        db_path: Path to the DuckDB database file
        
    Returns:
        Dictionary containing table and column metadata
    """
    click.echo(f"📊 Extracting metadata from {db_path}...")
    
    conn = duckdb.connect(db_path, read_only=True)
    
    # Get all tables
    tables_query = """
        SELECT 
            table_schema,
            table_name,
            table_type
        FROM information_schema.tables
        WHERE table_schema NOT IN ('information_schema', 'pg_catalog')
        ORDER BY table_schema, table_name
    """
    tables_df = conn.execute(tables_query).fetchdf()
    
    metadata = {
        "database": db_path,
        "tables": []
    }
    
    # For each table, get column information
    for _, table_row in tables_df.iterrows():
        schema = table_row['table_schema']
        table_name = table_row['table_name']
        full_table_name = f"{schema}.{table_name}" if schema != 'main' else table_name
        
        # Get columns with their metadata
        columns_query = f"""
            SELECT 
                column_name,
                data_type,
                is_nullable,
                column_default,
                character_maximum_length,
                numeric_precision,
                numeric_scale
            FROM information_schema.columns
            WHERE table_schema = '{schema}' AND table_name = '{table_name}'
            ORDER BY ordinal_position
        """
        columns_df = conn.execute(columns_query).fetchdf()
        
        # Try to get existing comments if they exist
        try:
            comment_query = f"""
                SELECT obj_description('{full_table_name}'::regclass, 'pg_class') as table_comment
            """
            table_comment = conn.execute(comment_query).fetchone()
        except:
            table_comment = None
        
        table_info = {
            "schema": schema,
            "name": table_name,
            "full_name": full_table_name,
            "type": table_row['table_type'],
            "existing_comment": table_comment[0] if table_comment and table_comment[0] else None,
            "columns": []
        }
        
        for _, col_row in columns_df.iterrows():
            col_info = {
                "name": col_row['column_name'],
                "data_type": col_row['data_type'],
                "is_nullable": col_row['is_nullable'] == 'YES',
                "default": str(col_row['column_default']) if pd.notna(col_row['column_default']) else None,
                "max_length": int(col_row['character_maximum_length']) if pd.notna(col_row['character_maximum_length']) else None,
                "precision": int(col_row['numeric_precision']) if pd.notna(col_row['numeric_precision']) else None,
                "scale": int(col_row['numeric_scale']) if pd.notna(col_row['numeric_scale']) else None,
            }
            table_info["columns"].append(col_info)
        
        metadata["tables"].append(table_info)
    
    conn.close()
    
    # Save to JSON
    output_file = OUTPUT_DIR / "Metadata.json"
    with open(output_file, 'w') as f:
        json.dump(metadata, f, indent=2)
    
    click.echo(f"✅ Metadata extracted: {len(metadata['tables'])} tables found")
    click.echo(f"   Saved to: {output_file}")
    
    return metadata


def sample_data(db_path: str, metadata: dict):
    """
    Step 2: Sample data from each table and create summary CSVs.
    
    Args:
        db_path: Path to the DuckDB database file
        metadata: Metadata dictionary from step 1
    """
    click.echo(f"\n🔬 Sampling data from tables...")
    
    conn = duckdb.connect(db_path, read_only=True)
    
    for table in metadata['tables']:
        table_name = table['full_name']
        click.echo(f"   Sampling {table_name}...")
        
        try:
            # Sample 1% of the data
            sample_query = f"SELECT * FROM {table_name} USING SAMPLE 1%"
            sample_df = conn.execute(sample_query).fetchdf()
            
            # Save sample to CSV
            sample_file = OUTPUT_DIR / f"sample_data_{table['name']}.csv"
            sample_df.to_csv(sample_file, index=False)
            
            # Run SUMMARIZE and save
            summarize_query = f"SUMMARIZE SELECT * FROM {table_name}"
            summary_df = conn.execute(summarize_query).fetchdf()
            
            summary_file = OUTPUT_DIR / f"summary_{table['name']}.csv"
            summary_df.to_csv(summary_file, index=False)
            
            click.echo(f"      ✓ Sampled {len(sample_df)} rows, saved to {sample_file.name}")
            click.echo(f"      ✓ Summary saved to {summary_file.name}")
            
        except Exception as e:
            click.echo(f"      ✗ Error sampling {table_name}: {e}", err=True)
            conn.close()
            raise
    
    conn.close()
    click.echo(f"✅ Data sampling complete")


def generate_descriptions(db_path: str, motherduck_db: str, metadata: dict) -> dict:
    """
    Step 3: Use MotherDuck Prompt function to generate AI descriptions.
    
    Args:
        db_path: Path to the local DuckDB database file
        motherduck_db: MotherDuck database name
        metadata: Metadata dictionary from step 1
        
    Returns:
        Updated metadata with AI-generated descriptions
    """
    click.echo(f"\n🤖 Generating AI descriptions using MotherDuck...")
    
    # Connect to MotherDuck
    token = os.getenv('MOTHERDUCK_TOKEN')
    if not token:
        raise ValueError("MOTHERDUCK_TOKEN not found in environment variables")
    
    # Connect to MotherDuck without specifying a database first
    click.echo(f"   Connecting to MotherDuck...")
    motherduck_conn = duckdb.connect(f'md:?motherduck_token={token}')
    
    # Create database if it doesn't exist
    click.echo(f"   Creating database '{motherduck_db}' if it doesn't exist...")
    motherduck_conn.execute(f"CREATE DATABASE IF NOT EXISTS {motherduck_db}")
    motherduck_conn.execute(f"USE {motherduck_db}")
    
    # Create table to store generated descriptions for review
    click.echo(f"   Creating descriptions table...")
    motherduck_conn.execute("""
        CREATE TABLE IF NOT EXISTS ai_generated_descriptions (
            object_type VARCHAR,
            object_name VARCHAR,
            parent_name VARCHAR,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # Clear existing descriptions for this run
    motherduck_conn.execute("DELETE FROM ai_generated_descriptions")
    
    local_conn = duckdb.connect(db_path, read_only=True)
    
    # Build batch data for all tables and columns
    click.echo(f"   Preparing batch prompts for {len(metadata['tables'])} tables...")
    table_prompts = []
    column_prompts = []
    
    for table in metadata['tables']:
        table_name = table['full_name']
        
        # Load sample and summary data for context
        sample_file = OUTPUT_DIR / f"sample_data_{table['name']}.csv"
        sample_df = local_conn.execute(f"SELECT * FROM '{sample_file}'").fetchdf()
        
        # Build characteristics string for table
        table_characteristics = f"""
Table: {table_name}
Columns: {', '.join([col['name'] for col in table['columns']])}
Sample Data Patterns (first few rows):
{sample_df.head(3).to_string(index=False) if len(sample_df) > 0 else 'No sample data available'}
"""
        
        table_prompt = f"""Write a 1-2 sentence description of what this database table represents and its business purpose. 
Focus on the semantic meaning and use case, not technical details like data types, nullability, or row counts.

{table_characteristics}"""
        
        table_prompts.append({
            'table_name': table_name,
            'prompt': table_prompt,
            'parent_name': metadata['database']
        })
        
        # Build column prompts for this table
        for col in table['columns']:
            sample_values = sample_df[col['name']].dropna().unique()[:5] if col['name'] in sample_df.columns and len(sample_df) > 0 else []
            sample_values_str = ', '.join([str(v)[:50] for v in sample_values]) if len(sample_values) > 0 else 'No sample data'
            
            col_characteristics = f"""
Column: {col['name']}
Table: {table_name}
Sample values: {sample_values_str}
Context: This column is part of a table with columns: {', '.join([c['name'] for c in table['columns'][:10]])}
"""
            
            col_prompt = f"""Write a brief 1-sentence description of what this column represents and its business meaning.
Focus on the semantic purpose, not technical details like data type, nullability, min/max values, or statistics.

{col_characteristics}"""
            
            column_prompts.append({
                'table_name': table_name,
                'column_name': col['name'],
                'prompt': col_prompt,
                'parent_name': table_name
            })
    
    # Batch generate table descriptions
    click.echo(f"   🚀 Generating {len(table_prompts)} table descriptions in parallel...")
    try:
        # Create a temporary table with all prompts
        table_prompts_df = pd.DataFrame(table_prompts)
        motherduck_conn.execute("CREATE TEMP TABLE table_prompts AS SELECT * FROM table_prompts_df")
        
        # Run Prompt function on all tables at once
        result = motherduck_conn.execute("""
            SELECT 
                table_name,
                parent_name,
                Prompt(prompt, model:='gpt-5') as description
            FROM table_prompts
        """).fetchall()
        
        # Store results in metadata and database
        table_desc_map = {row[0]: row[2] for row in result}
        for table in metadata['tables']:
            if table['full_name'] in table_desc_map:
                table['ai_description'] = table_desc_map[table['full_name']]
                click.echo(f"      ✓ {table['full_name']}: {table['ai_description'][:80]}...")
        
        # Bulk insert into ai_generated_descriptions
        for row in result:
            escaped_desc = row[2].replace("'", "''")
            escaped_table_name = row[0].replace("'", "''")
            escaped_parent = row[1].replace("'", "''")
            motherduck_conn.execute(f"""
                INSERT INTO ai_generated_descriptions (object_type, object_name, parent_name, description)
                VALUES ('table', '{escaped_table_name}', '{escaped_parent}', '{escaped_desc}')
            """)
        
        click.echo(f"   ✅ Generated {len(result)} table descriptions")
        
    except Exception as e:
        click.echo(f"      ✗ Error generating table descriptions: {e}", err=True)
        raise
    
    # Batch generate column descriptions
    click.echo(f"   🚀 Generating {len(column_prompts)} column descriptions in parallel...")
    try:
        # Create a temporary table with all column prompts
        column_prompts_df = pd.DataFrame(column_prompts)
        motherduck_conn.execute("CREATE TEMP TABLE column_prompts AS SELECT * FROM column_prompts_df")
        
        # Run Prompt function on all columns at once
        result = motherduck_conn.execute("""
            SELECT 
                table_name,
                column_name,
                parent_name,
                Prompt(prompt, model:='gpt-5') as description
            FROM column_prompts
        """).fetchall()
        
        # Store results in metadata and database
        col_desc_map = {(row[0], row[1]): row[3] for row in result}
        for table in metadata['tables']:
            for col in table['columns']:
                key = (table['full_name'], col['name'])
                if key in col_desc_map:
                    col['ai_description'] = col_desc_map[key]
        
        # Bulk insert into ai_generated_descriptions
        for row in result:
            escaped_desc = row[3].replace("'", "''")
            escaped_col_name = f"{row[0]}.{row[1]}".replace("'", "''")
            escaped_parent = row[2].replace("'", "''")
            motherduck_conn.execute(f"""
                INSERT INTO ai_generated_descriptions (object_type, object_name, parent_name, description)
                VALUES ('column', '{escaped_col_name}', '{escaped_parent}', '{escaped_desc}')
            """)
        
        click.echo(f"   ✅ Generated {len(result)} column descriptions")
        
    except Exception as e:
        click.echo(f"      ✗ Error generating column descriptions: {e}", err=True)
        raise
    
    motherduck_conn.close()
    local_conn.close()
    
    # Save updated metadata with descriptions
    output_file = OUTPUT_DIR / "Metadata_with_descriptions.json"
    with open(output_file, 'w') as f:
        json.dump(metadata, f, indent=2)
    
    click.echo(f"✅ AI descriptions generated and saved to {output_file}")
    click.echo(f"")
    click.echo(f"📋 Review descriptions in MotherDuck:")
    click.echo(f"   SELECT * FROM {motherduck_db}.ai_generated_descriptions")
    click.echo(f"   ORDER BY object_type, object_name")
    
    return metadata


def generate_sql_comments(metadata: dict, motherduck_db: Optional[str] = None) -> str:
    """
    Step 4: Generate SQL file with COMMENT statements.
    
    Args:
        metadata: Metadata dictionary with AI descriptions
        motherduck_db: Optional MotherDuck database name to read descriptions from
        
    Returns:
        Path to the generated SQL file
    """
    click.echo(f"\n📝 Generating SQL COMMENT statements...")
    
    # If motherduck_db provided, read descriptions from database table
    descriptions_map = {}
    if motherduck_db:
        token = os.getenv('MOTHERDUCK_TOKEN')
        if token:
            click.echo(f"   Reading descriptions from {motherduck_db}.ai_generated_descriptions...")
            try:
                conn = duckdb.connect(f'md:?motherduck_token={token}')
                conn.execute(f"USE {motherduck_db}")
                
                results = conn.execute("""
                    SELECT object_type, object_name, parent_name, description 
                    FROM ai_generated_descriptions
                """).fetchall()
                
                for obj_type, obj_name, parent_name, description in results:
                    descriptions_map[(obj_type, obj_name)] = description
                
                conn.close()
                click.echo(f"   ✓ Loaded {len(descriptions_map)} descriptions from database")
            except Exception as e:
                click.echo(f"   ⚠ Could not read from database, using metadata: {e}")
    
    sql_file = OUTPUT_DIR / "apply_comments.sql"
    
    with open(sql_file, 'w') as f:
        f.write("-- Auto-generated SQL comments for tables and columns\n")
        f.write("-- Generated by generate_comments.py\n\n")
        
        for table in metadata['tables']:
            table_name = table['full_name']
            
            # Table comment - prefer database version if available
            table_desc = descriptions_map.get(('table', table_name), table.get('ai_description'))
            if table_desc:
                # Escape single quotes in description
                description = table_desc.replace("'", "''")
                f.write(f"COMMENT ON TABLE {table_name} IS '{description}';\n")
                click.echo(f"   ✓ Added comment for table: {table_name}")
            
            # Column comments
            for col in table['columns']:
                col_full_name = f"{table_name}.{col['name']}"
                col_desc = descriptions_map.get(('column', col_full_name), col.get('ai_description'))
                if col_desc:
                    description = col_desc.replace("'", "''")
                    # Quote column name to handle spaces and reserved keywords
                    quoted_col_name = f'"{col["name"]}"'
                    f.write(f"COMMENT ON COLUMN {table_name}.{quoted_col_name} IS '{description}';\n")
            
            f.write("\n")
    
    click.echo(f"✅ SQL file generated: {sql_file}")
    return str(sql_file)


def apply_comments(motherduck_db: str, sql_file: str, dry_run: bool = False):
    """
    Step 5: Execute SQL comments against MotherDuck.
    
    Args:
        motherduck_db: MotherDuck database name
        sql_file: Path to SQL file with COMMENT statements
        dry_run: If True, only show what would be executed
    """
    click.echo(f"\n🚀 Applying comments to MotherDuck database: {motherduck_db}")
    
    if dry_run:
        click.echo("   🔍 DRY RUN MODE - No changes will be made")
        with open(sql_file, 'r') as f:
            click.echo("\nSQL to be executed:")
            click.echo("=" * 80)
            click.echo(f.read())
            click.echo("=" * 80)
        return
    
    # Connect to MotherDuck
    token = os.getenv('MOTHERDUCK_TOKEN')
    if not token:
        raise ValueError("MOTHERDUCK_TOKEN not found in environment variables")
    
    click.echo(f"   Connecting to MotherDuck...")
    conn = duckdb.connect(f'md:?motherduck_token={token}')
    
    # Create database if it doesn't exist
    click.echo(f"   Creating database '{motherduck_db}' if it doesn't exist...")
    conn.execute(f"CREATE DATABASE IF NOT EXISTS {motherduck_db}")
    conn.execute(f"USE {motherduck_db}")
    
    # Read and execute SQL file
    with open(sql_file, 'r') as f:
        sql_content = f.read()
    
    # Split by semicolons and execute each statement
    statements = [s.strip() for s in sql_content.split(';') if s.strip() and not s.strip().startswith('--')]
    
    for i, statement in enumerate(statements, 1):
        try:
            click.echo(f"   Executing statement {i}/{len(statements)}...")
            conn.execute(statement)
            click.echo(f"      ✓ Success")
        except Exception as e:
            click.echo(f"      ✗ Error: {e}", err=True)
            conn.close()
            raise
    
    conn.close()
    click.echo(f"✅ All comments applied successfully!")


@click.command()
@click.option('--db-path', default='sample_data.db', help='Path to local DuckDB database file')
@click.option('--motherduck-db', required=True, help='MotherDuck database name')
@click.option('--dry-run', is_flag=True, help='Show what would be done without making changes')
@click.option('--step', type=click.Choice(['all', 'extract', 'sample', 'generate', 'sql', 'apply']), 
              default='all', help='Which step to run')
def cli(db_path: str, motherduck_db: str, dry_run: bool, step: str):
    """
    Generate and apply AI-powered table/column comments for DuckDB/MotherDuck databases.
    
    Steps:
    1. extract - Extract metadata from local DuckDB
    2. sample - Sample and summarize data
    3. generate - Generate AI descriptions using MotherDuck Prompt
    4. sql - Generate SQL COMMENT statements
    5. apply - Apply comments to MotherDuck
    """
    ensure_output_dir()
    
    click.echo("=" * 80)
    click.echo("🎯 DuckDB/MotherDuck Comment Generator")
    click.echo("=" * 80)
    
    try:
        metadata = None
        
        if step in ['all', 'extract']:
            metadata = extract_metadata(db_path)
        
        if step in ['all', 'sample']:
            if not metadata:
                # Load from saved file
                metadata_file = OUTPUT_DIR / "Metadata.json"
                with open(metadata_file, 'r') as f:
                    metadata = json.load(f)
            sample_data(db_path, metadata)
        
        if step in ['all', 'generate']:
            if not metadata:
                metadata_file = OUTPUT_DIR / "Metadata.json"
                with open(metadata_file, 'r') as f:
                    metadata = json.load(f)
            metadata = generate_descriptions(db_path, motherduck_db, metadata)
        
        if step in ['all', 'sql']:
            if not metadata or 'ai_description' not in metadata['tables'][0]:
                # Load from saved file with descriptions
                metadata_file = OUTPUT_DIR / "Metadata_with_descriptions.json"
                with open(metadata_file, 'r') as f:
                    metadata = json.load(f)
            sql_file = generate_sql_comments(metadata, motherduck_db)
        
        if step in ['all', 'apply']:
            sql_file = OUTPUT_DIR / "apply_comments.sql"
            if not sql_file.exists():
                raise FileNotFoundError(f"SQL file not found: {sql_file}. Run with --step=sql first.")
            apply_comments(motherduck_db, str(sql_file), dry_run)
        
        click.echo("\n" + "=" * 80)
        click.echo("✅ Process completed successfully!")
        click.echo("=" * 80)
        
    except Exception as e:
        click.echo("\n" + "=" * 80)
        click.echo(f"❌ Error: {e}", err=True)
        click.echo("=" * 80)
        raise


if __name__ == '__main__':
    cli()

