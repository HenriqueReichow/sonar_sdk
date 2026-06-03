import sys
import os
import time

# Get the directory of the current script
current_script_dir = os.path.dirname(os.path.abspath(__file__))

# Allow importing the local SDK wrapper package from the sonar_sdk directory.
sys.path.insert(0, current_script_dir)

# Optionally allow importing the package directly as bvt_python if desired.
sys.path.insert(0, os.path.join(current_script_dir, "include"))

import include.bvt_python as bvt

from ctypes import *

def main():
    """
    Main function to demonstrate reading range profiles from a sonar file
    and saving beam, bin, and intensity data.
    """
    print("4")

    if len(sys.argv) == 2:
        data_file = sys.argv[1]
    elif len(sys.argv) > 2:
        print("Usage: python readrange.py [<sonar_file_path>]")
        print("Too many arguments provided. Exiting.")
        return 1
    else:
        data_file = os.path.join(current_script_dir, 'cut1.son')

    if not os.path.exists(data_file):
        print(f"Error: Sonar file not found at '{data_file}'. Please provide a valid path or ensure the default file exists.")
        return 1

    sdk_instance = None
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

        for i in range(ping_count):
            print(f"Reading ping {i+1} of {ping_count}...")

            ping = head.get_ping(i)
            if ping is None:
                print(f"  Error: Failed to get ping {i}. Skipping.")
                continue

            print(f"  Ping {i} retrieved.")

            range_profile = image_generator.get_range_profile(ping)
            if range_profile is None:
                print(f"  Error: Failed to get range profile for ping {i}. Skipping.")
                del ping
                continue

            print(f"  Range Profile for ping {i} retrieved.")

            number_of_ranges = range_profile.count
            print(f"  RangeProfile Count: {number_of_ranges}")

            # Lists to hold the data
            m_beams = []
            m_bins = []
            m_intensities = []

            # Get beam, bin, and intensity values
            for j in range(number_of_ranges):
                try:
                    # 'beam' can be thought of as the index 'j' of the beam
                    # 'bin' can also be thought of as the index 'j' for this 1D profile
                    # For a RangeProfile, each index 'j' corresponds to a specific beam/angle.
                    # The intensity is the return for that beam.
                    m_beams.append(j)
                    m_bins.append(j) # In a RangeProfile, bin can be the index along the profile
                    m_intensities.append(range_profile.get_intensity_value(j))
                except bvt.SDKError as e:
                    print(f"    Error getting range profile data at index {j}: {e}. Stopping for this ping.")
                    break

            print("\tBeam\tBin\tIntensity")

            output_filename = f"test_ping_{i}_data.txt" # Changed filename to reflect new format
            try:
                with open(output_filename, 'w') as output_file:
                    for k in range(len(m_beams)):
                        print(f"\t{m_beams[k]}\t{m_bins[k]}\t{m_intensities[k]}")
                        output_file.write(f"{m_beams[k]}, {m_bins[k]}, {m_intensities[k]}\n")
                print(f"Data for ping {i+1} saved to {output_filename}")
            except IOError as e:
                print(f"Error: Unable to open or write to file: {output_filename} - {e}")
                return 1

            if 'ping' in locals() and ping is not None:
                del ping
            if 'range_profile' in locals() and range_profile is not None:
                del range_profile

            print("\n")

    except bvt.SDKError as e:
        print(f"SDK Error: {e}")
        return 1
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        return 1
    finally:
        if son:
            if hasattr(son, 'destroy'):
                try:
                    son.destroy()
                    print("Sonar destroyed successfully.")
                except bvt.Error as e:
                    print(f"Error destroying sonar: {e}")
            else:
                print("Warning: Sonar object does not have a 'destroy' method. Manual cleanup might be required.")
        if bvt.SDK:
            try:
                bvt.SDK.shutdown()
                print("SDK uninitialized successfully.")
            except bvt.SDKError as e:
                print(f"Error uninitializing SDK: {e}")

    return 0

if __name__ == "__main__":
    sys.exit(main())
