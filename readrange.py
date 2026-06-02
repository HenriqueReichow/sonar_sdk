import sys
import os
import time
from datetime import datetime
import numpy as np 
from ctypes import * # Configure output to flush immediately for better debugging visibility during crashes
sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

# Get the directory of the current script
current_script_dir = os.path.dirname(os.path.abspath(__file__))

# Add the SDK's Python binding paths to sys.path
# IMPORTANT: Adjust these paths to where your bvt_sdk_4.2.0.9446 is located
sys.path.append(r'c:\Users\olive\OneDrive\Área de Trabalho\bvt_sdk_4.2.0.9446')
sys.path.append(r'c:\Users\olive\OneDrive\Área de Trabalho\bvt_sdk_4.2.0.9446\include\bvt_python')

# Import the BVT SDK Python wrapper
try:
    import include.bvt_python as bvt
except ImportError as e:
    print(f"FATAL ERROR: Could not import BVT SDK Python module. Please check your sys.path configuration and SDK installation.", file=sys.stderr)
    print(f"Paths searched: {sys.path}", file=sys.stderr)
    print(f"Details: {e}", file=sys.stderr)
    sys.exit(1)


def main():
    """
    Main function to demonstrate reading full sonar image (Beam x Bin) data
    from a sonar file and saving each ping's data as a .npy file,
    with ping timestamps in filenames.
    """
    print("Script started.")
    print(f"Current working directory: {os.getcwd()}")

    # Handle command-line arguments for the sonar data file
    if len(sys.argv) == 2:
        data_file = sys.argv[1]
    elif len(sys.argv) > 2:
        print("Usage: python readrange.py [<sonar_file_path>]", file=sys.stderr)
        print("Too many arguments provided. Exiting.", file=sys.stderr)
        return 1
    else:
        # Default data file. 
        # RECOMMENDATION: Use 'swimmer.son' as it's explicitly used in the C++ OpenCV
        # image example. 'RangeData.son' might only contain RangeProfile data.
        path='exp3'
        data_file = f'{path}.son' 
        # If you are absolutely sure 'RangeData.son' contains full image data,
        # you can comment out the line above and uncomment the line below.
        # data_file = 'RangeData.son' 

    if not os.path.exists(data_file):
        print(f"ERROR: Sonar file not found at '{data_file}'. Please provide a valid path or ensure the default file exists.", file=sys.stderr)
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
            print("ERROR: Failed to create sonar object (BVTSonar_Create failed).", file=sys.stderr)
            return 1

        son.open("FILE".encode("utf-8"), data_file.encode("utf-8"))
        print(f"Sonar opened: {data_file}")

        head = son.get_head(0)
        if head is None:
            print("ERROR: Failed to get head from sonar (BVTSonar_GetHead failed).", file=sys.stderr)
            return 1
        print("Head retrieved.")

        image_generator = bvt.ImageGenerator() 
        image_generator.set_head(head)
        print("ImageGenerator set up.")

        ping_count = head.ping_count
        print(f"Head Ping Count: {ping_count}")

        if ping_count == 0:
            print("WARNING: No pings found in the sonar file. Exiting.", file=sys.stderr)
            return 0 

        for i in range(ping_count):
            print(f"\n--- Processing ping {i+1} of {ping_count} ---")

            ping = head.get_ping(i)
            if ping is None:
                print(f"    ERROR: Failed to get ping {i} (BVTHead_GetPing failed). Skipping this ping.", file=sys.stderr)
                continue 

            print(f"    Ping {i} retrieved successfully.")

            try:
                ping_timestamp_float = ping.timestamp
                # Convert Unix timestamp to a datetime object, assuming local time
                ping_datetime = datetime.fromtimestamp(ping_timestamp_float) 
                # Format timestamp for a filename (e.g., 20250725_145230_123456)
                timestamp_str = ping_datetime.strftime("%Y%m%d_%H%M%S_%f")
                print(f"    Ping Timestamp: {ping_datetime} (Formatted: {timestamp_str})")
            except AttributeError:
                print("    WARNING: ping.timestamp attribute not found. Falling back to ping index for filename.", file=sys.stderr)
                timestamp_str = f"ping_{i:04d}" 
            except Exception as e:
                print(f"    ERROR: Problem getting/formatting ping timestamp for ping {i}: {e}. Falling back to ping index for filename.", file=sys.stderr)
                timestamp_str = f"ping_{i:04d}" 

            mag_image = ping.get_image_r_theta() 
            
            if mag_image is None:
                print(f"    ERROR: Failed to get magnitude image for ping {i} (BVTPing_GetImage failed). Skipping this ping.", file=sys.stderr)
                del ping 
                continue 

            print(f"Magnitude Image for ping {i} retrieved successfully.")

            image_width = mag_image.width   
            image_height = mag_image.height 
            
            
            print(f"    Image Dimensions: Width (Beams)={image_width}, Height (Bins)={image_height}")

            if image_width == 0 or image_height == 0:
                print(f"    WARNING: Image dimensions are zero (Width={image_width}, Height={image_height}) for ping {i}. No image data to save. Skipping this ping.", file=sys.stderr)
                del ping
                del mag_image
                continue 

            raw_data_address = mag_image.bits 
            print(f"    Raw data address from mag_image.bits: {raw_data_address}")
            print(f"    Type of mag_image.bits: {type(raw_data_address)}") 
            
        
            sonar_image_2d = np.zeros(shape=(image_width,image_height))
            try:
                for t in range(image_width):
                    for p in range(image_height):
                        #print(t,p)
                        sonar_image_2d[t][p]=mag_image.get_pixel(p,t)
                print(f"    NumPy array successfully created and reshaped. Shape: {sonar_image_2d.shape}, Dtype: {sonar_image_2d.dtype}")

            #except Exception as e:
            except:
                # This 'except' block *should* now catch the ValueError if the address is bad,
                # preventing a direct crash and providing a cleaner error message.
                print(f"    ERROR: Failed to convert image bits to NumPy array for ping {i}: {e}. Skipping data extraction for this ping.", file=sys.stderr)
                del ping
                if 'mag_image' in locals() and mag_image is not None:
                    del mag_image
                continue 
            # --- END OF NumPy Conversion ---
            mag_image.fov_max_angle
            output_filename = f"{path}\{timestamp_str}.npy" 
            output_filename_image=f"{path}\{timestamp_str}.pgm"
            print(f"    Attempting to save data to: {output_filename}")
            
            try:
                np.save(output_filename, sonar_image_2d)
                mag_image.save_pgm(output_filename_image.encode("utf-8"))
                print(f"    {mag_image.fov_max_angle} {mag_image.fov_max_angle}")
                
                print(f"    SUCCESS: Full image data for ping {i+1} saved to {output_filename}")
            except IOError as e:
                print(f"    CRITICAL ERROR: Unable to save .npy file: {output_filename} - {e}. Exiting script.", file=sys.stderr)
                return 1 
            except Exception as e:
                print(f"    CRITICAL ERROR: An unexpected error occurred while saving .npy file: {output_filename} - {e}. Exiting script.", file=sys.stderr)
                return 1

            if 'ping' in locals() and ping is not None:
                del ping
            if 'mag_image' in locals() and mag_image is not None:
                del mag_image

            print("-" * 40)

    except bvt.Error as e:
        print(f"SDK Error: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"An unexpected error occurred: {e}", file=sys.stderr)
        return 1
    finally:
        # --- Clean up SDK resources ---
        # Note: The warning "Sonar object does not have a 'destroy' method." indicates that
        # the Python wrapper might not expose explicit destroy methods for all objects,
        # relying on Python's garbage collection for underlying C++ objects.
        # However, for the top-level Sonar and SDK, explicit uninitialization is often provided.
        if son:
            # Check if the 'destroy' method exists on the sonar object
            if hasattr(son, 'destroy'): 
                try:
                    son.destroy()
                    print("Sonar destroyed successfully.")
                except bvt.Error as e:
                    print(f"Error destroying sonar: {e}", file=sys.stderr)
            else:
                print("Warning: Sonar object does not have a 'destroy' method. Manual cleanup might be required.")
        
        if bvt.SDK:
            try:
               #bvt.SDK.uninitialize()
                print("SDK uninitialized successfully.")
            except bvt.Error as e:
                print(f"Error uninitializing SDK: {e}", file=sys.stderr)

    print("Script finished.")
    return 0 

if __name__ == "__main__":
    sys.exit(main())