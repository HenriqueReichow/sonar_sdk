import sys
import os
import time
from datetime import datetime

# Get the directory of the current script (readrange.py)
current_script_dir = os.path.dirname(os.path.abspath(__file__))
# Construct the path to the 'SonarSDK-Python' directory
project_root_dir = current_script_dir

sys.path.append(r'c:\Users\olive\OneDrive\Área de Trabalho\bvt_sdk_4.2.0.9446')
sys.path.append(r'c:\Users\olive\OneDrive\Área de Trabalho\bvt_sdk_4.2.0.9446\include\bvt_python')

import include.bvt_python as bvt

from ctypes import *

def main():
    """
    Main function to demonstrate reading range profiles from a sonar file
    and saving beam, bin, and intensity data, with timestamps in filenames.
    """
    #print("4")

    if len(sys.argv) == 2:
        data_file = sys.argv[1]
    elif len(sys.argv) > 2:
        print("Usage: python readrange.py [<sonar_file_path>]")
        print("Too many arguments provided. Exiting.")
        return 1
    else:
        # Default data file. Ensure this file is in the same directory as the script,
        # or provide a full path if it's elsewhere.
        data_file = 'exp1.son' 

    if not os.path.exists(data_file):
        print(f"Error: Sonar file not found at '{data_file}'. Please provide a valid path or ensure the default file exists.")
        return 1

    son = None
    head = None
    image_generator = None

    try:
        bvt.SDK.init()
        print("SDK initialized.")
        print(f"SDK Major Version: {bvt.SDK.major_version()}")

        son = bvt.Sonar()
        if son is None:
            print("Error: Failed to create sonar object.")
            return 1

        # The .encode("utf-8") is important for string arguments when dealing with ctypes/C APIs.
        son.open("FILE".encode("utf-8"), data_file.encode("utf-8"))
        print(f"Sonar opened: {data_file}")

        head = son.get_head(0)
        if head is None:
            print("Error: Failed to get head from sonar.")
            return 1
        print("Head retrieved.")

        image_generator = bvt.ImageGenerator()
        image_generator.set_head(head)
        print("ImageGenerator set up.")

        ping_count = head.ping_count
        print(f"Head Ping Count: {ping_count}")

        # Iterate through all pings in the sonar file
        for i in range(ping_count):
            print(f"Reading ping {i+1} of {ping_count}...")

            ping = head.get_ping(i)
            if ping is None:
                print(f"    Error: Failed to get ping {i}. Skipping.")
                continue

            print(f"    Ping {i} retrieved.")

            # --- MODIFICATION START ---
            # Get the timestamp from the ping
            # Assuming ping.timestamp exists and returns a Unix timestamp (float)
            try:
                ping_timestamp_float = ping.timestamp
                # Convert Unix timestamp to a datetime object
                ping_datetime = datetime.fromtimestamp(ping_timestamp_float)
                # Format the datetime object into a string suitable for a filename
                # Example: 20250725_142004_123456
                timestamp_str = ping_datetime.strftime("%Y%m%d_%H%M%S_%f")
                print(f"    Ping Timestamp: {ping_datetime} (Formatted: {timestamp_str})")
            except AttributeError:
                print("    Warning: ping.timestamp attribute not found. Falling back to ping index for filename.")
                timestamp_str = f"ping_{i}" # Fallback if timestamp isn't available
            except Exception as e:
                print(f"    Error getting/formatting ping timestamp for ping {i}: {e}. Falling back to ping index for filename.")
                timestamp_str = f"ping_{i}" # Fallback for other errors

            # --- MODIFICATION END ---

            range_profile = image_generator.get_range_profile(ping)
            if range_profile is None:
                print(f"    Error: Failed to get range profile for ping {i}. Skipping.")
                # Explicitly delete ping if its range_profile couldn't be retrieved
                del ping 
                continue

            print(f"    Range Profile for ping {i} retrieved.")

            number_of_ranges = range_profile.count
            print(f"    RangeProfile Count: {number_of_ranges}")

            # Lists to hold the data for the current ping
            m_beams = []
            m_bins = []
            m_intensities = []

            # Get beam, bin, and intensity values for each range in the profile
            for j in range(number_of_ranges):
                try:
                    m_beams.append(j)
                    m_bins.append(j) 
                    m_intensities.append(range_profile.get_intensity_value(j))
                except bvt.Error as e:
                    print(f"    Error getting range profile data at index {j}: {e}. Stopping for this ping.")
                    break # Stop processing this ping if an error occurs

            print("\tBeam\tBin\tIntensity")

            # --- MODIFICATION START ---
            # Define the output filename using the timestamp
            output_filename = f"exp1\{timestamp_str}.txt" 
            # --- MODIFICATION END ---

            try:
                with open(output_filename, 'w') as output_file:
                    # Write header (optional, but good for CSV-like data)
                    output_file.write("Beam,Bin,Intensity\n") 
                    for k in range(len(m_beams)):
                        print(f"\t{m_beams[k]}\t{m_bins[k]}\t{m_intensities[k]}")
                        output_file.write(f"{m_beams[k]}, {m_bins[k]}, {m_intensities[k]}\n")
                print(f"Data for ping {i+1} saved to {output_filename}")
            except IOError as e:
                print(f"Error: Unable to open or write to file: {output_filename} - {e}")
                return 1 # Exit if file writing fails

            # Explicitly delete objects to free underlying C resources
            if 'ping' in locals() and ping is not None:
                del ping
            if 'range_profile' in locals() and range_profile is not None:
                del range_profile

            print("\n") # Add a newline for better readability between pings

    except bvt.Error as e:
        # Catch SDK-specific errors
        print(f"SDK Error: {e}")
        return 1
    except Exception as e:
        # Catch any other unexpected errors
        print(f"An unexpected error occurred: {e}")
        return 1
    finally:
        # Ensure cleanup is performed even if errors occur
        if son:
            # Check if the destroy method exists before calling, as not all BVT objects might have it
            if hasattr(son, 'destroy'): 
                try:
                    son.destroy()
                    print("Sonar destroyed successfully.")
                except bvt.Error as e:
                    print(f"Error destroying sonar: {e}")
            else:
                print("Warning: Sonar object does not have a 'destroy' method. Manual cleanup might be required.")
        
        # Uninitialize the SDK
        if bvt.SDK:
            try:
                #bvt.SDK.uninitialize()
                print("SDK uninitialized successfully.")
            except bvt.Error as e:
                print(f"Error uninitializing SDK: {e}")

    return 0

if __name__ == "__main__":
    sys.exit(main())