// Offline authoring tool. Emits vertex/visibility weights only, no photo pixels.
// g++ -O3 -std=c++17 weights.cpp -I/usr/include/opencv4 -lopencv_imgproc -lopencv_core -ljpeg -lz -o weights
// ./weights outlines.txt devqueue/vistas
#include <opencv2/imgproc.hpp>
#include <jpeglib.h>
#include <zlib.h>
#include <fstream>
#include <sstream>
#include <iostream>
#include <map>
using namespace cv;
using namespace std;
using Loop = pair<int, vector<Point>>;
const int W=3840, H=2400;
const Size grid(W/2,H/2), coarse(W/4,H/4);
Mat load(const string& path) {
    FILE *f=fopen(path.c_str(),"rb");
    if(!f) throw runtime_error(path);
    jpeg_decompress_struct jpeg{};
    jpeg_error_mgr err;
    jpeg.err=jpeg_std_error(&err);
    jpeg_create_decompress(&jpeg);
    jpeg_stdio_src(&jpeg,f);
    jpeg_read_header(&jpeg,TRUE);
    jpeg_start_decompress(&jpeg);
    CV_Assert(jpeg.output_width==W && jpeg.output_height==H && jpeg.output_components==3);
    Mat color(H,W,CV_8UC3);
    while(jpeg.output_scanline<H){
        auto row=color.ptr(jpeg.output_scanline);
        jpeg_read_scanlines(&jpeg,&row,1);
    }
    jpeg_finish_decompress(&jpeg);
    jpeg_destroy_decompress(&jpeg);
    fclose(f);
    return color;
}
void pack(ofstream& file,const Mat& data){
    CV_Assert(data.isContinuous());
    uLong size=data.total()*data.elemSize(), n=compressBound(size);
    vector<Bytef> bytes(n);
    CV_Assert(compress2(bytes.data(),&n,data.ptr(),size,6)==Z_OK);
    file.write((char*)bytes.data(),n);
}
// For a point behind a shoulder, encode an offset to the nearest exposed part
// of the static set. One unit = 4 source pixels, signed about 128.
Mat reach(const Mat& mask,int padding){
    Mat small, labels, dist;
    resize(mask,small,coarse,0,0,INTER_AREA);
    threshold(small,small,7,255,THRESH_BINARY);
    dilate(small,small,Mat(),Point(-1,-1),padding);
    distanceTransform(small,dist,labels,DIST_L2,5,DIST_LABEL_PIXEL);
    vector<Point> points(labels.total()+1);
    for(int y=0;y<labels.rows;y++)for(int x=0;x<labels.cols;x++)
        if(!small.at<uchar>(y,x))points[labels.at<int>(y,x)]=Point(x,y);
    Mat field(coarse,CV_8UC2,Scalar(128,128));
    for(int y=0;y<labels.rows;y++)for(int x=0;x<labels.cols;x++){
        Point step=points[labels.at<int>(y,x)]-Point(x,y);
        field.at<Vec2b>(y,x)=Vec2b(saturate_cast<uchar>(128+step.x),saturate_cast<uchar>(128+step.y));
    }
    return field;
}
void bake(const string& root,const string& key,const vector<Loop>& loops){
    auto src=load(root+key+".jpg");
    bool flock=key=="geese";
    Mat small, approx(grid,CV_8U,Scalar(0)), cls=approx.clone(), ids=approx.clone();
    resize(src,small,grid,0,0,INTER_AREA);
    int i=0;
    for(const auto& [radius,points]:loops){
        if(!radius)return; // A continuous school uses the complete volume.
        vector<vector<Point>> poly{points};
        fillPoly(approx,poly,Scalar(radius>0?255:0));
        fillPoly(ids,poly,Scalar(++i));
        fillPoly(cls,poly,Scalar(radius>0?GC_FGD:GC_BGD));
        polylines(cls,poly,true,Scalar(GC_PR_FGD),cvRound(abs(radius)*16./3.));
    }
    cls.setTo(GC_PR_BGD,(cls==GC_PR_FGD)&(approx==0));
    Mat mask;
    if(flock||key=="goldfish"||key=="squirrel"){
        Mat gray, limit;
        cvtColor(src,gray,COLOR_RGB2GRAY);
        dilate(approx,limit,Mat(),Point(-1,-1),26);
        resize(limit,limit,src.size(),0,0,INTER_NEAREST);
        if(flock)gray.convertTo(mask,CV_8U,-3.,3.*202.);
        else if(key=="goldfish")gray.convertTo(mask,CV_8U,6.,-12.);
        else gray.convertTo(mask,CV_8U,7.,-119.);
        bitwise_and(mask,limit,mask);
        if(flock){
            // Label each goose independently, including separated primaries.
            Mat closest,d;
            distanceTransform(255-approx,d,closest,DIST_L2,5,DIST_LABEL_PIXEL);
            vector<uchar> name(grid.area()+1);
            for(int y=0;y<ids.rows;y++)for(int x=0;x<ids.cols;x++)
                if(ids.at<uchar>(y,x))name[closest.at<int>(y,x)]=ids.at<uchar>(y,x);
            for(int y=0;y<ids.rows;y++)for(int x=0;x<ids.cols;x++)
                ids.at<uchar>(y,x)=name[closest.at<int>(y,x)];
        }
    }else{
        Mat bg,fg;
        grabCut(small,cls,Rect(),bg,fg,2,GC_INIT_WITH_MASK);
        Mat coarseMask=(cls&1)*255;
        resize(coarseMask,mask,src.size(),0,0,INTER_LINEAR);
        // Resolve sub-grid edges against the original RGB gradients.
        Mat a,b;
        mask.convertTo(a,CV_32F,1./255.);
        src.convertTo(b,CV_32F);
        Mat weighted;
        merge(vector<Mat>{a,a,a},weighted);
        Mat mean=b.mul(weighted);
        blur(a,a,Size(15,15)); blur(b,b,Size(15,15)); blur(mean,mean,Size(15,15));
        for(int y=0;y<H;++y)for(int x=0;x<W;++x){
            float p=a.at<float>(y,x);
            if(p<.015 || p>.985)continue;
            Vec3f f=mean.at<Vec3f>(y,x)/p;
            Vec3f g=(b.at<Vec3f>(y,x)-mean.at<Vec3f>(y,x))/(1.f-p);
            Vec3f v=Vec3f(src.at<Vec3b>(y,x))-g;
            Vec3f u=f-g;
            float t=mask.at<uchar>(y,x)/255.f;
            mask.at<uchar>(y,x)=saturate_cast<uchar>(255*(v.dot(u)+410*t)/(u.dot(u)+410));
        }
    }
    if(flock){
        // Keep white cheek patches and underwings enclosed by feathers.
        vector<vector<Point>> outlines;
        findContours(mask>19,outlines,RETR_EXTERNAL,CHAIN_APPROX_SIMPLE);
        for(size_t k=0;k<outlines.size();++k)
            if(contourArea(outlines[k])>55000)drawContours(mask,outlines,k,Scalar(255),FILLED);
    }
    if(key=="shark"){
        // A thin, translucent caudal fin crosses both pelagic and sand colours.
        vector<Point> tail{{509,205},{551,216},{549,201},{545,185},{552,194},{556,212},
                           {553,265},{551,231},{518,227},{491,233}};
        for(auto &p:tail)p=Point(cvRound(p.x*16./3.),cvRound(p.y*16./3.));
        fillPoly(mask,vector<vector<Point>>{tail},Scalar(255));
    }
    GaussianBlur(mask,mask,Size(5,5),.88);
    auto field=reach(mask,(key=="clown"||key=="tang"||key=="shark")?8:
                          (key=="fox"||key=="arctic"||key=="turtle")?5:(flock?3:2));
    ofstream out(root+key+".skin",ios::binary);
    out.write("DQ01",4);
    if(flock) {
        Mat full;
        resize(ids,full,src.size(),0,0,INTER_NEAREST);
        // At the two wing crossings, foreground primaries occlude the next bird.
        auto ownership=[&](vector<Point> points,int owner){
            for(auto &p:points)p=Point(cvRound(p.x*16./3.),cvRound(p.y*16./3.));
            fillPoly(full,vector<vector<Point>>{points},Scalar(owner));
        };
        ownership({{305,211},{333,201},{340,220},{341,257},{320,261},{309,227}},4);
        ownership({{263,191},{307,195},{306,224},{279,223}},1);
        ownership({{337,180},{411,164},{439,215},{462,262},{365,272},{344,254},{343,226}},5);
        // Encode the owner and opacity in one byte, with 32 levels per bird.
        for(int y=0;y<H;y++)for(int x=0;x<W;x++){
            auto &v=mask.at<uchar>(y,x);
            if(v)v=32*full.at<uchar>(y,x)+cvRound(v*31./255.);
        }
    }
    Mat combined;
    vconcat(mask,field.reshape(1,300),combined);
    pack(out,combined);
    cout<<key<<"  "<<out.tellp()<<endl;
}
int main(int argc,char **argv){
    if(argc<3)return 2;
    setNumThreads(3);
    ifstream file(argv[1]);
    string key,line;
    vector<Loop> loops;
    auto finish=[&]{
        if(!key.empty() && (argc==3 || key==argv[3])){
            setRNGSeed(19);
            bake(string(argv[2])+"/",key,loops);
        }
        loops.clear();
    };
    while(getline(file,line)){
        if(line.empty()||line[0]=='#')continue;
        if(line.front()=='['){finish(); key=line.substr(1,line.size()-2); continue;}
        istringstream row(line);
        int r,x,y;row>>r;
        vector<Point> points;
        while(row>>x>>y)points.push_back(Point(cvRound(x*8./3.),cvRound(y*8./3.)));
        loops.emplace_back(r,points);
    }
    finish();
}
