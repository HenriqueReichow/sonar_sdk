import os
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import cv2
from PIL import Image

def pgm2png(file_path:str,output_file:str):
    cv2.imread(file_path,-1)
    matrix=np.asanyarray(cv2.imread(file_path,-1))
    max_value=matrix.max()
    matrix=(matrix/max_value*1.15)*255
    matrix=matrix.astype(np.uint8)
    cartesian_image=Image.fromarray(matrix,mode="L")
    cartesian_image.save(output_file,format='PNG')

def synchronize_data(image_folder, csv_file, output_folder, initial_csv_datetime_str=None):
    """
    Synchronizes image data with CSV data based on timestamps.

    Args:
        image_folder (str): Path to the folder containing .npy image files.
        csv_file (str): Path to the CSV file with sensor data.
        output_folder (str): Path to the folder where synchronized data will be saved.
        initial_csv_datetime_str (str, optional): A real-world datetime string
            (e.g., '2024-12-11 13:54:00.000') that corresponds to the
            first timestamp in the CSV file (timestamp(ms) = 0 for the microcontroller).
            If None, the script will assume the first image timestamp is a close
            approximation for the start of the microcontroller's recording.
    """
    # --- 1. Load and Process Image Timestamps ---
    print("Processing image files...")
    image_data = []
    for filename in os.listdir(image_folder):
        if filename.endswith(".npy"):
            try:
                # Extract timestamp from filename (e.g., 20241211_135413_703000)
                timestamp_str_parts = filename.split('_')
                date_part = timestamp_str_parts[0]
                time_part = timestamp_str_parts[1]
                microseconds_part = timestamp_str_parts[2].split('.')[0] # Remove .npy extension

                # Construct a full datetime string for parsing
                full_datetime_str = f"{date_part}{time_part}{microseconds_part}"
                # Format: YYYYMMDDHHMMSSmicroseconds
                # Example: 20241211135413703000
                image_datetime = datetime.strptime(full_datetime_str, "%Y%m%d%H%M%S%f")
                image_data.append({"filename": filename, "datetime": image_datetime})
            except ValueError as e:
                print(f"Warning: Could not parse datetime from image filename '{filename}': {e}")
    
    # Sort image data by datetime
    image_data.sort(key=lambda x: x["datetime"])
    print(f"Found {len(image_data)} image files.")

    # --- 2. Load and Process CSV Data ---
    print("Processing CSV data...")
    try:
        df_csv = pd.read_csv(csv_file)
        # Ensure 'timestamp(ms)' column exists
        if 'timestamp(ms)' not in df_csv.columns:
            raise ValueError("CSV file must contain a 'timestamp(ms)' column.")
    except FileNotFoundError:
        print(f"Error: CSV file '{csv_file}' not found.")
        return
    except Exception as e:
        print(f"Error reading CSV file: {e}")
        return

    # Calculate real-world datetimes for CSV
    if initial_csv_datetime_str:
        # User provided a specific start time for the microcontroller's 0ms
        try:
            initial_csv_datetime = datetime.strptime(initial_csv_datetime_str, "%Y-%m-%d %H:%M:%S.%f")
        except ValueError:
            print(f"Error: Invalid initial_csv_datetime_str format. Please use YYYYoutput_image_filename-MM-DD HH:MM:SS.ms (e.g., '2024-12-11 13:54:00.000').")
            return
        # Assuming the initial_csv_datetime_str corresponds to timestamp(ms) = 0
        df_csv['real_datetime'] = initial_csv_datetime + pd.to_timedelta(df_csv['timestamp(ms)'], unit='ms')
    else:
        # Infer the start time of the microcontroller's clock from the first image.
        # This is an approximation.
        if not image_data:
            print("Error: No image files found to infer initial CSV datetime. Please provide initial_csv_datetime_str.")
            return

        # Use the datetime of the first image as a reference point for the earliest CSV timestamp.
        # We assume the microcontroller started around the time the first image was taken.
        first_csv_timestamp_ms = df_csv['timestamp(ms)'].iloc[0]
        # The 'base_datetime' is the real-world time when the microcontroller's timestamp was 0.
        # So, base_datetime = first_image_datetime - first_csv_timestamp_ms
        base_datetime = image_data[0]['datetime'] - timedelta(milliseconds=first_csv_timestamp_ms)
        df_csv['real_datetime'] = base_datetime + pd.to_timedelta(df_csv['timestamp(ms)'], unit='ms')
        print(f"Inferred microcontroller start time (0ms) at: {base_datetime}")


    # --- 3. Synchronize Data ---
    print("Synchronizing data...")
    synchronized_records = []
    
    # Create an index for faster lookup of images
    image_datetimes = [item['datetime'] for item in image_data]
    
    for _, row in df_csv.iterrows():
        csv_dt = row['real_datetime']
        
        # Find the closest image timestamp
        # Using a simple iteration for demonstration, for very large datasets
        # you might consider using a more optimized search (e.g., binary search if sorted)
        
        closest_image = None
        min_time_diff = timedelta.max
        
        for img_info in image_data:
            time_diff = abs(csv_dt - img_info['datetime'])
            if time_diff < min_time_diff:
                min_time_diff = time_diff
                closest_image = img_info
            # Optimization: If the image datetimes are sorted and we've passed
            # the closest one, we can break early.
            elif img_info['datetime'] > csv_dt and closest_image:
                break

        if closest_image:
            # Load the .npy image
            image_path = os.path.join(image_folder, closest_image['filename'])
            try:
                image_array = np.load(image_path)
            except Exception as e:
                print(f"Warning: Could not load image '{image_path}': {e}")
                image_array = None # or handle as appropriate

            record = {
                'image_filename': closest_image['filename'],
                'image_datetime': closest_image['datetime'],
                'csv_datetime': csv_dt,
                'time_difference_ms': min_time_diff.total_seconds() * 1000,
                'XKF3': row['XKF3[0].IPN'],
                'Roll': row['AHR2.Roll'],
                'Pitch': row['AHR2.Pitch'],
                'Yaw': row['AHR2.Yaw'],
                'image_data': image_array # The actual numpy array
            }
            synchronized_records.append(record)
        else:
            print(f"Warning: No matching image found for CSV entry at {csv_dt}")

    # --- 4. Save Synchronized Data ---
    if not os.path.exists(output_folder):
        os.makedirs(output_folder)

    # You can save the synchronized data in various ways:
    # Option A: Save a new CSV with image filenames and original CSV data
    df_synchronized_summary = pd.DataFrame([
        {
            'image_filename': rec['image_filename'],
            'image_datetime': rec['image_datetime'],
            'csv_datetime': rec['csv_datetime'],
            'time_difference_ms': rec['time_difference_ms'],
            'XKF3': rec['XKF3'],
            'Roll': rec['Roll'],
            'Pitch': rec['Pitch'],
            'Yaw': rec['Yaw']
        }
        for rec in synchronized_records
    ])
    summary_output_path = os.path.join(output_folder, "synchronized_summary.csv")
    df_synchronized_summary.to_csv(summary_output_path, index=False)
    print(f"Synchronized summary saved to: {summary_output_path}")

# 1. Define your paths
image_folder_path = "path/to/your/image_folder"  # e.g., "data/images"
csv_file_path = "path/to/your/sensor_data.csv"    # e.g., "data/sensor_data.csv"
output_directory = "path/to/your/output"        # e.g., "synchronized_output"

# 2. (Optional) Provide the real-world datetime for the microcontroller's 0ms timestamp
#    If you know the exact time the microcontroller started its timer.
#    Example: '2024-12-11 13:54:00.000' if 0ms in CSV corresponds to this time.
#    If you don't provide this, the script will infer the microcontroller's start time
#    based on the first image's timestamp and the first CSV entry's millisecond value.
initial_mc_start_datetime = None # Set to None to infer, or provide a string like 'YYYY-MM-DD HH:MM:SS.ms'

# 3. Run the synchronization
if __name__ == "__main__":
    # --- Set these paths for your actual data ---
    image_folder_path = "exp3/"
    csv_file_path = "posistionEXP3.csv"
    output_directory = "test_output/"

    synchronize_data(image_folder_path, csv_file_path, output_directory,
                     initial_csv_datetime_str=None) # Or provide '2024-07-30 15:00:00.000' for example