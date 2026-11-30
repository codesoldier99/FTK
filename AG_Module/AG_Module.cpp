// AG_Module.cpp : 定义 DLL 应用程序的导出函数。
//

#include "stdafx.h"
#include "AG_Module.h"

extern "C" void __stdcall SurfMatch(cv::Mat& img1, cv::Mat& img2, cv::Mat& img3)//使用Surf特征进行配准的函数
{
	cv::Ptr<cv::xfeatures2d::SURF> detector = cv::xfeatures2d::SurfFeatureDetector::create(800);
	std::vector<cv::KeyPoint> kp1, kp2, kp3;
	detector->detect(img1, kp1);
	detector->detect(img2, kp2);
	detector->detect(img3, kp3);

	cv::Ptr<cv::xfeatures2d::SURF> extractor = cv::xfeatures2d::SURF::create();
	cv::Mat des1, des2, des3;
	extractor->compute(img1, kp1, des1);
	extractor->compute(img2, kp2, des2);
	extractor->compute(img3, kp3, des3);

	cv::FlannBasedMatcher matcher;
	std::vector<cv::DMatch> matches1_2, matches1_3;
	matcher.match(des1, des2, matches1_2);
	matcher.match(des1, des3, matches1_3);
	std::sort(matches1_2.begin(), matches1_2.end());
	std::sort(matches1_3.begin(), matches1_3.end());

	// Remove not so good matches
	float GOOD_MATCH_PERCENT = 0.2f;
	int numGoodMatches1_2 = static_cast<int>(matches1_2.size() * GOOD_MATCH_PERCENT);
	int numGoodMatches1_3 = static_cast<int>(matches1_3.size() * GOOD_MATCH_PERCENT);
	matches1_2.erase(matches1_2.begin() + numGoodMatches1_2, matches1_2.end());
	matches1_3.erase(matches1_3.begin() + numGoodMatches1_3, matches1_3.end());

	std::vector<cv::Point2f> points1_2, points2, points1_3, points3;

	for (size_t i = 0; i < matches1_2.size(); i++)
	{
		points1_2.push_back(kp1[matches1_2[i].queryIdx].pt);
		points2.push_back(kp2[matches1_2[i].trainIdx].pt);
	}

	for (size_t i = 0; i < matches1_3.size(); i++)
	{
		points1_3.push_back(kp1[matches1_3[i].queryIdx].pt);
		points3.push_back(kp3[matches1_3[i].trainIdx].pt);
	}

	// Find homography
	cv::Mat H12 = findHomography(points1_2, points2, cv::RANSAC);
	cv::Mat H13 = findHomography(points1_3, points3, cv::RANSAC);

	// Use homography to warp image
	cv::Mat Image2_aligned, Image3_aligned;
	cv::warpPerspective(img2, Image2_aligned, H12, img1.size());
	cv::warpPerspective(img3, Image3_aligned, H13, img1.size());

	// 裁剪图像以保留相似部分
	std::vector<cv::Point2f> allPoints1 = points1_2;
	allPoints1.insert(allPoints1.end(), points1_3.begin(), points1_3.end());
	cv::Rect roi = cv::boundingRect(allPoints1); // 计算ROI

	cv::Mat Image1_cropped = img1(roi).clone(); // 使用 clone() 复制 ROI 区域
	cv::Mat Image2_cropped = Image2_aligned(roi).clone();
	cv::Mat Image3_cropped = Image3_aligned(roi).clone();

	cv::resize(Image1_cropped, img1, img1.size()); // 直接将裁剪后的图像赋值给原始图像
	cv::resize(Image2_cropped, img2, img2.size());
	cv::resize(Image3_cropped, img3, img3.size());
}
