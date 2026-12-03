import os
from . import getinfo
import sys
import re
from importlib.resources import files as _files
import operator as op
import logging

logger = logging.getLogger(__name__)

'''
localcrawler crawls through the local file path, then calls helper functions in the package to getinfo.
It finally returns a list of dict. eg {'project': 'CMIP6', 'path': '/uda/CMIP6/CDRMIP/NCC/NorESM2-LM/esm-pi-cdr-pulse/r1i1p1f1/Emon/zg/gn/v20191108/zg_Emon_NorESM2-LM_esm-pi-cdr-pulse_r1i1p1f1_gn_192001-192912.nc', 'variable': 'zg', 'mip_table': 'Emon', 'model': 'NorESM2-LM', 'experiment_id': 'esm-pi-cdr-pulse', 'ensemble_member': 'r1i1p1f1', 'grid_label': 'gn', 'temporal subset': '192001-192912', 'institute': 'NCC', 'version': 'v20191108'}
'''

def crawlLocal(projectdir, dictFilter,dictFilterIgnore,configyaml,slow, zarr=False):
    '''
    crawl through the local directory and run through the getInfo.. functions
    :param projectdir:
    :return:listfiles which has a dictionary of all key/value pairs for each file to be added to the csv
    '''
    listfiles = []
    pat = None
    if "realm" in dictFilter.keys() and "frequency" in dictFilter.keys():
        pat = re.compile('({}/{}/{}/{})'.format(dictFilter["realm"],"ts",dictFilter["frequency"],dictFilter["chunk_freq"]))
    
    orig_pat = pat

    if configyaml:
       headerlist = configyaml.headerlist
    else:
       logger.debug("Unable to get headerlist from config yaml")
       raise AttributeError("Unable to get headerlist from config yaml")

    #For those columns that we cannot find in input path template or input file template from config yaml, we have hooks
    #now to look up the netcdf dataset if slow option is True
    #todo catch exceptions upon further testing
    list_ptemplate = []
    list_ftemplate = []
    set_ptemplate = set()
    set_ftemplate = set()

    if configyaml:
        if configyaml.input_path_template and configyaml.input_file_template:
          list_ptemplate = configyaml.input_path_template
          list_ftemplate = configyaml.input_file_template
    else:
          logger.debug("input_file_template is not set. Check your configuration")
          raise AttributeError("input_file_template is not set. Check your configuration")
    set_ptemplate = set(list_ptemplate)
    set_ftemplate = set(list_ftemplate)
    if len(set_ptemplate) > 0:
       diffcols  = [x for x in headerlist  if x not in set_ptemplate]
    if len(set_ftemplate) > 0:
      missingcols = [col for col in diffcols if col not in set_ftemplate]
      missingcols.remove("path") #because we get this anyway
      logger.debug("Missing cols from metadata sources: %s", missingcols)
    #Creating a dictionary to track the unique datasets we come across when using slow mode
    #The values are lists tracking var_id,realm,etc.. and the keys are the standard names
    unique_datasets = {'':''}
 
    #TODO INCLUDE filter in traversing through directories at the top
    for dirpath, dirs, files in os.walk(projectdir):
        searchpath = dirpath
        if (orig_pat is None):
            pat = dirpath  #we assume matching entire path
        if pat is not None:
            m = re.search(pat, searchpath)
            if zarr:
               if getinfo.is_zarr_store(dirpath):
                   #the crawled directory itself is a zarr store; emit it and do not walk its internals
                   logger.debug("%s detected as zarr store", projectdir) 
                   dirs[:] = []
                   dirpath, store_basename = os.path.split(os.path.normpath(dirpath))
                   entries = [store_basename]
               else:
                   store_flags = {d: getinfo.is_zarr_store(os.path.join(dirpath, d)) for d in dirs}
                   entries = [d for d in dirs if store_flags[d]]
                   dirs[:] = [d for d in dirs if not store_flags[d]]
            else:
               entries = files
            for filename in entries:
               # get info from filename
               filepath = os.path.join(dirpath,filename)  # 1 AR: Bugfix: this needs to join dirpath and filename to get the full path to the file
 
               if not zarr and not filename.lower().endswith(".nc"):
                   logger.debug("FILE does not end with .nc. Skipping %s", filepath)
                   continue
               if zarr and "static" in getinfo.strip_zarr_suffix(filename).split("."):
                   logger.debug("Skipping static Zarr store %s", filepath)
                   continue
               #if our filename expectations are not met compared to the output_file_path_template in config, skip the loop. TODO revisit for statics
               if not zarr and "static" not in filename:
                   if (len(filename.split('.'))-1 != len(set_ftemplate) 
                   and len(filename.split('_')) > 2 
                   and len(filename.split('_')) != len(set_ftemplate)):
                       logger.debug("Skipping %s", filename)
                       continue

               logger.debug("%s/%s", dirpath, filename)
               dictInfo = {}
               dictInfo = getinfo.getProject(projectdir, dictInfo)
               # get info from filename
               dictInfo["path"]=filepath

               if zarr:
                   dictInfo = getinfo.getInfoFromZarrFilename(filename,dictInfo,configyaml)
               elif op.countOf(filename,".") == 1:
                   stem, extension = os.path.splitext(filename)
                   if len(stem.split("_")) < 6:
                       # When the filename stem doesn't have sections delimited by a dot
                       # (NOT: <stem>.<with>.<dots>.nc; RATHER: <stemwithoutdots>.nc),
                       # the code expects that the stem has the following format:
                       # <varname>_<table_id>_<modelname>_<expname>_<ens>_<grid>.nc
                       # Without this check, getinfo.getInfoFromFilename() may throw an IndexError
                       # if those 6 sections aren't there.
                       # TODO: Determine if this is really how we should be handling this case.
                       logger.warning("Skipping filename with unexpected format: %s ", filename)
                       continue

                   dictInfo = getinfo.getInfoFromFilename(filename,dictInfo)
               else:
                   dictInfo = getinfo.getInfoFromGFDLFilename(filename,dictInfo,configyaml)

               variable_id = ""
               if "variable_id" in dictInfo.keys():
                   if dictInfo["variable_id"] is not None:
                       variable_id = dictInfo["variable_id"] 

               dictInfo = getinfo.getInfoFromGFDLDRS(dirpath, projectdir, dictInfo,configyaml,variable_id)
               list_bad_modellabel = ["","piControl","land-hist","piClim-SO2","abrupt-4xCO2","hist-piAer","hist-piNTCF","piClim-ghg","piClim-OC","hist-GHG","piClim-BC","1pctCO2"]
               list_bad_chunklabel = ['DO_NOT_USE']

               if "source_id" in dictInfo: 
                   if dictInfo["source_id"] in list_bad_modellabel:
                       logger.info("Found experiment name in model column, skipping this possibly bad DRS filename %s", filepath)
                       continue
               if "chunk_freq" in dictInfo:
                   if dictInfo["chunk_freq"] in list_bad_chunklabel:
                       logger.info("Found bad chunk, skipping this possibly bad DRS filename %s", filepath)
                       continue     
               # remove those keys that are not CSV headers 
               # move it so its one time 
               rmkeys = []
               for dkeys in dictInfo.keys():
                  if dkeys not in headerlist:
                      rmkeys.append(dkeys) 
               rmkeys = list(set(rmkeys))
               for k in rmkeys: dictInfo.pop(k,None)
               # todo do the reverse if slow is on. Open file no matter what and populate dictionary values and if there is something missed out
               # we can scan filenames or config etc 
               #here, we will see if there are missing header values and compare with file attributes if slow option is turned on
               # TODO: Possibly use slow option if lookup table can't find standard_name
               if slow == True and bool(dictInfo) == True:
                    #TODO Possibly improvement: get a list of all files to be opened, dmget the files at once or in logical batches before examining with xarray
                    
                    #todo we could look at var attributes, but right now we stick to those that are necessary. scope to extend this easily to missngcols or if header info is not in config yaml
                    if "standard_name" in missingcols:

                        # Set standard_name as na to avoid error from getInfoFromVarAtts
                        dictInfo["standard_name"] = "na"

                        # qualities define the uniqueness and help us determine when to open files. here, we define uniqueness by var_id. We store the var_id's + their standard_names in unique_datasets{} and the current var_id being checked as a variable called 'qualities'. If a var_id/standard_name pair stored in unique_datasets aligns with the current var_id being checked, we won't open the file and will instead use the standard_name already found
                        #TODO extend this to append other qualities later
                        qualities=(dictInfo["variable_id"])
                        if qualities in unique_datasets.keys():
                            standard_name=unique_datasets[qualities]
                            dictInfo["standard_name"]=standard_name
                        else:
                            logger.info("Retrieving standard_name from %s", filename)
                            try:
                                getinfo.getInfoFromVarAtts(dictInfo["path"],dictInfo["variable_id"],dictInfo)
                            except Exception:
                                logger.warning("Unable to retrieve standard_name from %s; continuing with offline lookup fallback", dictInfo["path"], exc_info=True)
                            unique_datasets.update({ qualities : dictInfo.get("standard_name", "na") })

               #replace frequency as needed 
               if 'frequency' in dictInfo.keys():
                   yamlfile = _files('catalogbuilder').joinpath('intakebuilder/dat/gfdlcmipfreq.yaml') #using _files due to bug when using files
                   cmipfreq = None
                   cmipfreq = getinfo.getFreqFromYAML(yamlfile,gfdlfreq=dictInfo['frequency'])
                   if cmipfreq is not None:
                       logger.info("Using CMIP style frequency as determined by %s", yamlfile)
                       dictInfo['frequency'] = cmipfreq 
               listfiles.append(dictInfo)
    return listfiles
