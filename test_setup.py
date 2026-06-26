import cv2
import numpy as np

def generate_dummy_assets():
    # 1. 生成 5 秒钟的测试录屏视频 (150 帧, 30 fps, 分辨率 1280x720)
    # 视频中画一个不断向右移动的浅蓝色圆形，模拟鼠标操作
    width, height = 1280, 720
    fps = 30
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    out = cv2.VideoWriter('recording.mp4', fourcc, fps, (width, height))
    
    print("正在生成测试录屏 'recording.mp4'...")
    for i in range(150):
        # 渐变背景 (深蓝色到深灰色)
        img = np.zeros((height, width, 3), dtype=np.uint8)
        color_val = int(50 + (i / 150) * 100)
        img[:, :] = (color_val, 40, 30)
        
        # 绘制一个白色方块代表操作视窗
        cv2.rectangle(img, (100, 100), (width - 100, height - 150), (60, 60, 60), -1)
        
        # 模拟鼠标移动的圆形
        cx = int(200 + (width - 400) * (i / 150))
        cy = int(360 + 100 * np.sin(i / 10))
        cv2.circle(img, (cx, cy), 12, (235, 206, 135), -1) # 浅蓝色圆形
        cv2.circle(img, (cx, cy), 8, (255, 255, 255), 2)  # 白色边缘
        
        out.write(img)
        
    out.release()
    print("测试视频生成成功！")
    
    # 2. 生成配音台词 script.txt
    print("正在生成旁白脚本 'script.txt'...")
    with open('script.txt', 'w', encoding='utf-8') as f:
        f.write("欢迎使用 AI 视频自动剪辑工具。这里展示了自动配音、背景音乐和字幕的合成效果。")
    print("旁白脚本生成成功！")

if __name__ == "__main__":
    generate_dummy_assets()
