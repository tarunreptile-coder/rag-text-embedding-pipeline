import os
import pyodbc
import boto3 
import json 
import time # Import time for sleep functionality

# --- Global Initialization (Runs once per environment/container) ---

# Initialize the Secrets Manager client globally
secrets_client = boto3.client('secretsmanager')

# --- Configuration Variables (Reads from Lambda Environment Variables) ---

PINECONE_INDEX_NAME = os.environ.get('PINECONE_INDEX_ENV') 
DATABASE_SECRET_NAME = 'prod/data-rag-app/db-creds'

# Configuration for retry logic
MAX_RETRIES = 3
INITIAL_BACKOFF_SECONDS = 2

def get_db_credentials(secret_name):
    """Retrieves and parses database credentials from AWS Secrets Manager."""
    try:
        get_secret_value_response = secrets_client.get_secret_value(SecretId=secret_name)
    except Exception as e:
        # Re-raise the exception with a clear message if Secrets Manager fails
        raise Exception(f"AWS Secrets Manager ClientError retrieving '{secret_name}': {e}") from e

    if 'SecretString' in get_secret_value_response:
        secret = get_secret_value_response['SecretString']
    else:
        raise ValueError("Secret is not in string format.")

    # Assuming your secret is a JSON string
    secret_dict = json.loads(secret)
    
    return {
        'host': secret_dict.get('host'),
        'dbname': secret_dict.get('dbname'),
        'username': secret_dict.get('username'),
        'password': secret_dict.get('password'),
    }

def connect_with_retry(connection_string, max_retries, initial_delay):
    """
    Attempts to establish a pyodbc connection with exponential backoff and retry logic.
    This handles transient errors like connection or login timeouts.
    """
    cnxn = None
    for attempt in range(max_retries):
        try:
            print(f"Attempting SQL connection (Attempt {attempt + 1}/{max_retries})...")
            # 3. Establish the connection
            cnxn = pyodbc.connect(connection_string)
            print("SUCCESS: pyodbc connection established successfully!") 
            return cnxn
        
        except pyodbc.OperationalError as e:
            # OperationalError often includes Login timeout failed errors
            if attempt < max_retries - 1:
                delay = initial_delay * (2 ** attempt)
                print(f"Connection failed on attempt {attempt + 1}: {e}. Retrying in {delay} seconds...")
                time.sleep(delay)
            else:
                # If it's the last attempt, re-raise the exception
                print(f"All {max_retries} connection attempts failed. Re-raising the final exception.")
                raise e
        except Exception as e:
            # Handle other unexpected errors that might occur during connection
            raise Exception(f"An unexpected error occurred during connection attempt {attempt + 1}: {e}") from e
    
    # This line should technically be unreachable if logic is sound, but included for completeness
    return cnxn 


def lambda_handler(event, context):
    cnxn = None # Initialize cnxn to None
    try:
        # Check for Pinecone ENV
        if not PINECONE_INDEX_NAME:
            raise ValueError("PINECONE_INDEX_ENV environment variable is not set.")

        # 1. Get database credentials
        db_creds = get_db_credentials(DATABASE_SECRET_NAME)
        
        db_user = db_creds.get('username')
        db_pass = db_creds.get('password')
        db_server = db_creds.get('host')
        db_name = db_creds.get('dbname')
        
        print(f"Attempting to connect with User: {db_user}, Server: {db_server}, DB: {db_name}")

        # 2. Define the corrected connection string
        CONNECTION_STRING = (
            "DRIVER={ODBC Driver 18 for SQL Server};"
            f"SERVER={db_server};"
            f"DATABASE={db_name};"
            f"UID={db_user};"
            f"PWD={db_pass};"
            "LoginTimeout=5;"
            "Encrypt=no;"  
            "TrustServerCertificate=yes"
        )

        # 3. Establish the connection using the retry mechanism
        cnxn = connect_with_retry(CONNECTION_STRING, MAX_RETRIES, INITIAL_BACKOFF_SECONDS)
        
        # 4. Use the connection
        # Example: cnxn.cursor().execute("SELECT GETDATE()")
            
        return {
            'statusCode': 200,
            'body': json.dumps({'message': 'SQL Connection and initial checks passed.', 'index': PINECONE_INDEX_NAME})
        }

    except Exception as e:
        # Catches the OperationalError after all retries fail, or any subsequent error
        print(f"An error occurred during connection or execution: {e}")
        # Note: Connection close is now handled by the finally block below
        raise e
    
    finally:
        # 5. Ensure connection is closed on both success and failure paths
        if cnxn:
            print("Successfully closing SQL connection.")
            cnxn.close()
