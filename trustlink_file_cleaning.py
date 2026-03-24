import pandas as pd
import re
import os
from datetime import datetime

# Define file paths
input_file_path = r".\input\TRUSTLINK.xlsx"
output_dir = r".\output"
output_filename = f"STPLINK_AGRI_ACC_{datetime.now().strftime('%Y%m%d')}"

# Read the Excel file
df = pd.read_excel(input_file_path)

# Function to remove special characters
def remove_special_characters(val):
    if isinstance(val, str):
        return re.sub(r'[^A-Za-z0-9 ]+', '', val)
    return val

# Apply the function to all columns
df = df.applymap(remove_special_characters)

# Save the DataFrame to a CSV file
csv_file_path = os.path.join(output_dir, output_filename + ".csv")
df.to_csv(csv_file_path, index=False, header=False)

# Rename the file to remove the extension
final_file_path = os.path.join(output_dir, output_filename)
os.rename(csv_file_path, final_file_path)

print(f"File saved successfully as {final_file_path}")