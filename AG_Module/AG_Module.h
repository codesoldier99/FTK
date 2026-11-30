// 下列 ifdef 块是创建使从 DLL 导出更简单的
// 宏的标准方法。此 DLL 中的所有文件都是用命令行上定义的 AG_MODULE_EXPORTS
// 符号编译的。在使用此 DLL 的
// 任何其他项目上不应定义此符号。这样，源文件中包含此文件的任何其他项目都会将
// AG_MODULE_API 函数视为是从 DLL 导入的，而此 DLL 则将用此宏定义的
// 符号视为是被导出的。
#ifdef AG_MODULE_EXPORTS
#define AG_MODULE_API __declspec(dllexport)
#else
#define AG_MODULE_API __declspec(dllimport)
#endif

// Windows 头文件: 
#include "stdafx.h"
#include "opencv2/opencv.hpp"
#include "opencv/cv.h"
#include "opencv/highgui.h"
//#include "opencv2/ts.hpp"
//#include "opencv2/core/private.hpp"
#include "opencv2/core/core.hpp"
#include "opencv2/imgproc.hpp"
#include "opencv2/imgcodecs.hpp"
#include "opencv2/imgproc/imgproc_c.h"
#include "opencv2/highgui.hpp"
#include "opencv2/xfeatures2d/nonfree.hpp"
#include "opencv2/features2d.hpp"
#include "opencv2/xfeatures2d.hpp"
#include "opencv2/calib3d/calib3d.hpp"
//#include "opencv2/legacy/legacy.hpp"  
extern "C" AG_MODULE_API void __stdcall SurfMatch(cv::Mat& img1, cv::Mat& img2, cv::Mat& img3);