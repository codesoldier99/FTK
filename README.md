# ZDevelop_Confocal算法插件

#### 介绍
基于OpenCV3.1.0和OPenCV310-contrib的算法插件库，用于向ZDevelop中集成图像处理/分析算法。

#### 软件架构
使用VS2013进行编译，依赖库及使用说明均在压缩包中。

#### 使用说明
1.将demo_porcessor.dll和AG_Module.dll复制粘贴至ZDevelop.exe同一目录下；

2.将opencv文件夹中的文件粘贴至ZDevelop.exe同一目录下；

3.在“开发软件”界面打开以后：

	1）加载demo_processor插件：

	if(HQExtProcessor==nil) then

	CFC:load_plugin("lib_HDXStage.dll");

end

-- 加载一个插件类

if(HQExtProcessor~=nil and G_DemoPro==nil) then

	print("建立插件类\r\n");

	G_DemoPro=HQExtProcessor();
	
	--加载插件
	G_DemoPro:LoadPlugin("demo_processor.dll");--这个demo_processor.dll就是你写的插件
	
end;

	2）进行DLL测试

//测试图像空间开辟及读取

Image1 = cvMat();

Image2 = cvMat();

Image3 = cvMat();

Image3 = cv.ReadImg(cv.Path.."0.bmp");

Image2 = cv.ReadImg(cv.Path.."1.bmp");

Image1 = cv.ReadImg(cv.Path.."2.bmp");

//将读取出的三波段图像读入算法插件

G_DemoPro:Process(1,"三波段图像读取",Image1);

G_DemoPro:Process(2,"三波段图像读取",Image2);

G_DemoPro:Process(3,"三波段图像读取",Image3);

//DLL测试（后续可以定制更多功能）

G_DemoPro:Process(1,"DLL测试",Image1);

//将处理后的图像从插件中读取出来

G_DemoPro:Process(1,"匹配后图像获取",Image1);

G_DemoPro:Process(2,"匹配后图像获取",Image2);

G_DemoPro:Process(3,"匹配后图像获取",Image3);

//将读取出来的图像显示在界面上
App.ImgDisp.Disp_Main(1,Image1);
App.ImgDisp.Disp_Main(2,Image2);
App.ImgDisp.Disp_Main(3,Image3);
