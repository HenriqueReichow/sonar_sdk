import numpy as np
from PIL import Image
import cv2
import csv
import tqdm

def combine_images_pixelwise(image_paths, output_path="combined_image.png"):
    """
    Combines 2 or 3 images by averaging their pixels.

    All images are resized to the dimensions of the first image in the list
    to allow for pixel-by-pixel operations. The output image will have the
    same size as the first input image.

    Args:
        image_paths (list): A list of paths to the images.
                            Should contain 2 or 3 image paths.
        output_path (str): The path to save the combined image.
    """
    if not 2 <= len(image_paths) <= 3:
        print("Error: Please provide 2 or 3 image paths.")
        return

    try:
        # Open images and convert to grayscale ('L')
        images = [Image.open(path).convert("L") for path in image_paths]
    except FileNotFoundError:
        print(f"Error: One or more image paths are invalid: {image_paths}")
        return
    except Exception as e:
        print(f"Error opening images: {e}")
        return

    # --- Image Resizing ---
    # All images must be the same size for pixel math.
    # We will use the size of the first image as the target size.
    target_size = images[0].size
    resized_images = [img.resize(target_size) for img in images]

    # --- Pixel Averaging using NumPy for efficiency ---
    # Convert images to NumPy arrays. We use a float type for calculations
    # to avoid data overflow issues when summing pixel values.
    arrays = [np.array(img, dtype=np.float32) for img in resized_images]

    # Sum the arrays element-wise
    summed_array = np.sum(arrays, axis=0)

    # Divide by the number of images to get the average
    average_array = summed_array / len(images)

    # Convert the resulting float array back to an 8-bit integer array for image saving
    final_array = average_array.astype(np.uint8)

    # Create a new PIL image from the final array
    combined_image = Image.fromarray(final_array)

    try:
        combined_image.save(output_path)
        print(f"Images combined successfully and saved to {output_path}")
    except Exception as e:
        print(f"Error saving image: {e}")



def pgm2png(file_path:str,output_path:str):
    #file_path=f"exp3/20241211_140352_388000.pgm"
    #img_name=file_path-".pgm"
    cv2.imread(file_path,-1)
    matrix=np.asanyarray(cv2.imread(file_path,-1))
    theta,radius=matrix.shape
    filter_matrix=np.zeros_like(matrix)
    max_value=matrix.max()
    for t in range(theta):
        for r in range(radius):
            if matrix[t][r]>max_value*0.3:
                filter_matrix[t][r]=(matrix[t][r]/max_value)*255

    filter_matrix=filter_matrix.astype(np.uint8)
    cartesian_image=Image.fromarray(filter_matrix,mode="L")
    cartesian_image.save(output_path,format='PNG')



sinc_data=f"SEE-Real-Images/single-view/synchronized_summary.csv"
sinc_data_multiview=f"SEE-Real-Images/multi-view/synchronized_summary.csv"
with open(sinc_data, newline='') as f:
    reader = csv.reader(f)
    summary = list(reader)
    summary.pop(0)


a=0
image_filename=2
time_difference_ms=0
xkf3=0
roll=0
pitch=0
yaw=0
with open(sinc_data_multiview,"w") as file:
    file.write("image_filename,time_difference_ms,XKF3,Roll,Pitch,Yaw\n")
    for i,itens in enumerate(tqdm.tqdm(summary)):
        time_difference_ms+=float(itens[3])
        xkf3+=float(itens[4])
        roll+=float(itens[5])
        pitch+=float(itens[6])
        yaw+=float(itens[7])
        a=a+1
        if a==3:
            file.write(f"{int(image_filename)},{time_difference_ms/a},{xkf3/a},{roll/a},{pitch/a},{yaw/a}\n")
            image_filename+=3
            time_difference_ms=0
            xkf3=0
            roll=0
            pitch=0
            yaw=0
            a=0


# for itens in tqdm.tqdm(summary):
#     a=itens[0].replace(".png",".pgm")
#     b=itens[0].replace(".pgm",".png")
#     input_path=(f"exp3/{a}")
#     output_path=(f"SEE-Real-Images/imgs_filter/{b}")
#     pgm2png(input_path,output_path)
 
#     #print(image_name)